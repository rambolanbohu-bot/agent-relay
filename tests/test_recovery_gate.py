"""RC15 candidate 8: the project-wide recovery gate.

Invariant: a collaboration project (one created with run.py create) that has an
unresolved durable final-reply consumption, or a confirmed send without its
"sent" message, does not advance, send, read or resume until the missing
message has been recorded correctly by the operator. Nothing is replayed or
resent automatically. Other projects are not affected.

Same harness as tests/test_advance_native.py: the real Runner, Adapter, ledger
and locks; only the native host round trip is a synthetic host. Crashes are real
process exits (os._exit) right after the durable record.

    G01 crash after consumption, then a send on the same site
    G02 ... a send on the other site
    G03 ... a read from the other site
    G04 ... resume
    G05 a send after the refused resume
    G06 repeated orchestrator restarts: the gate stays effective
    G07 an older unresolved consumption is not hidden by a newer transaction
    G08 several unresolved consumptions block until all are recovered
    G09 an unrelated project keeps working
    G10 a consumption racing the next send cannot bypass the gate (a), and an
        in-progress reader does not cause a spurious pause (b)
    G11 incorrect recovery records do not clear the gate
    G12 a correct recovery allows resume and normal continuation, exactly once
    G13 the normal three-round native-host advance has no spurious pause
    G14 ledger corruption or a failed recovery write never clears the gate
    S01 confirmed send, crash before its "sent" message: blocked, not lost
    E01 Adapter.send / read_latest called directly (adapter.py CLI) on a blocked
        collaboration project: refused before any command (also the Muse preflight)
    E02 standalone adapter use (no project record) is not gated
    L01 lock order project -> transaction -> ledger; no lock taken twice
    V01 a correct recovery with a wrong turn_number is rejected; the correct turn
        then closes it and the turns continue 3, 4
    V02 an incorrect recovery, then a correct one: the incorrect record stays in
        the ledger as history but is not in the transcript and not counted
    V03 the consumed record's own stored hash/length and the recovery record's are
        verified: neither an altered consumption nor a bad recovery line clears
    V04 a second recovery of an item already recovered is not counted
    V05 a wrong sender (otherwise correct), wrong transaction or origin is
        rejected; run.py recover then derives every field and closes the item
    V06 two concurrent run.py recover calls for one item: exactly one message
    V07 confirmed-send recovery with wrong references, direction, sender or text
        is rejected; the correct text closes it
    V08 several items: the later one is refused first (raw and recover), then
        chronological recovery, exactly once; turns stay consecutive, the round
        limit is reached exactly at turn 6
    V09 a confirmed send without a recorded content hash can never be closed:
        neither by a hand-written record nor by run.py recover
    V10 a sent record whose send_nonce and message_id name different sends closes
        neither of them
    V11 items are recovered in authoritative event order (final consumption, send
        confirmation), by both paths: send then reply (a), reply then send (b),
        confirmation order rather than send_intent order (c); V08: two replies
    V12 if the ledger's sequence numbers do not establish the order, nothing is
        recovered

Every blocked send asserts: no new send_intent, no command dispatched to the
host, no new turn, no new consumption. RUN_SOURCE=<package root> runs the tests
against another package. PositiveControlCandidate7 runs them against frozen
candidate 7 (its ZIP) and requires the listed tests to FAIL; the Mutation class
removes one part of the gate at a time and requires the matching test to FAIL.
Synthetic data only.
"""
import contextlib
import io
import json
import multiprocessing as mp
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_advance_native as adv  # noqa: E402

PKG = adv.PKG
PID = adv.PID
OTHER = "P-OTHER"
C7_ZIP = os.path.join(PKG, "candidate", "rc15", "rc15-candidate-7-29e7e78.zip")
CTX = mp.get_context("spawn")
WAIT = 60
STAGE = 1.0
ORIGINS = adv.ORIGINS
_sha = adv._sha
call = adv.call

T1, T2, T3 = "RC15-G-ROUND-1", "RC15-G-ROUND-2", "RC15-G-ROUND-3"
SCRIPT = {_sha(T1): [("SYNTH-REPLY-1", False)], _sha(T2): [("SYNTH-REPLY-2", False)],
          _sha(T3): [("SYNTH-REPLY-3", False)], _sha("RC15-G-OTHER"): [("SYNTH-OTHER", False)]}


# --- worker processes (top level: importable by spawn) ---------------------------
def recover_worker(root, script, seq, barrier, q):
    run, r = adv.runner(root, script)
    barrier.wait(WAIT)
    code, res = call(r.recover, PID, seq)
    q.put((code, res.get("status") or res.get("error"), res.get("reason")))


def crash_after_send_success_worker(root, script, text_path):
    """advance --reply-file that dies right after the confirmed send was recorded."""
    run, r = adv.runner(root, script)
    real = run.file_log.append_record

    def die_after_success(path, record):
        out = real(path, record)
        if record.get("kind") == "send_success":
            os._exit(9)
        return out
    run.file_log.append_record = die_after_success
    call(r.advance, PID, reply_file=text_path, site="chatgpt")


def racing_send_worker(root, script, text_path, s_ready, r_consumed, q):
    """advance --reply-file; inside Adapter.send, after the adapter's own early checks and
    right before it takes the transaction lock, let a reader consume first."""
    run, r = adv.runner(root, script)
    real_lock = r.adapter._tx_lock
    state = {"first": True}

    def hooked():
        if state["first"]:
            state["first"] = False
            s_ready.set()
            r_consumed.wait(WAIT)
        return real_lock()
    r.adapter._tx_lock = hooked
    code, res = call(r.advance, PID, reply_file=text_path, site="chatgpt")
    q.put(("sender", code, res.get("status") or res.get("error"), len(r.adapter._write_command.__self__.commands)))


def adapter_reader_worker(root, script, s_ready, r_consumed, q):
    """A reader that consumes through the adapter directly (not run.py), never records a message."""
    run, r = adv.runner(root, script)
    s_ready.wait(WAIT)
    res = r.adapter.read_latest("chatgpt", PID)
    r_consumed.set()
    q.put(("reader", bool(res.get("found")), res.get("error")))


def slow_recording_reader_worker(root, script, r_consumed, s_started, q):
    """run.py advance (read) that pauses between the durable consumption and the message record."""
    run, r = adv.runner(root, script)
    real = run.file_log.append_record

    def pause_after_final(path, record):
        out = real(path, record)
        if str(record.get("detail", "")).startswith("final:"):
            r_consumed.set()
            s_started.wait(WAIT)
            time.sleep(STAGE)          # the other orchestrator is now trying to advance
        return out
    run.file_log.append_record = pause_after_final
    code, res = call(r.advance, PID, site="chatgpt")
    q.put(("slow", code, res.get("status") or res.get("error")))


def second_orchestrator_worker(root, script, r_consumed, s_started, q):
    run, r = adv.runner(root, script)
    r_consumed.wait(WAIT)
    s_started.set()
    code, res = call(r.advance, PID, site="chatgpt")
    q.put(("second", code, res.get("status") or res.get("error")))


def run_procs(procs):
    for p in procs:
        p.start()
    for p in procs:
        p.join(WAIT)
    for p in procs:
        if p.is_alive():
            p.terminate()
            p.join(5)
            raise AssertionError("worker did not finish within %ss" % WAIT)


class _Gate(adv._Base):
    def setUp(self):
        super().setUp()
        self.start(SCRIPT)

    # -- helpers ------------------------------------------------------------------
    def restart(self):
        self.run, self.r = adv.runner(self.root, self.script)
        return self.r

    def host(self):
        return self.r.adapter._write_command.__self__

    def crash_consume(self):
        """Consume the reply to the latest chatgpt send durably, then crash."""
        p = CTX.Process(target=adv.crash_after_consume_worker, args=(self.root, self.script))
        run_procs([p])
        self.assertEqual(p.exitcode, 9)
        self.restart()

    def snapshot(self):
        led = self.ledger()
        return {"intents": [x["nonce"] for x in led if x.get("kind") == "send_intent"],
                "finals": len(self.finals()), "messages": len(self.messages()),
                "turn": max([m.get("turn_number", 0) for m in self.messages()] or [0])}

    def assert_refused(self, result, before, dispatched=0):
        code, res = result
        self.assertEqual((code, res.get("status")), (1, "manual_recovery_required"), res)
        self.assertTrue(res.get("recovery"), res)
        self.assertNotIn("content", res)
        self.assertNotIn("SYNTH-", json.dumps(res))           # content-free references only
        self.assertEqual(self.snapshot(), before)               # no send_intent, turn, message, consumption
        self.assertEqual(len(self.host().commands), dispatched, self.host().commands)

    def blocked_sends(self, before):
        self.restart()
        self.assert_refused(call(self.r.advance, PID, reply_file=self.reply_file(T2), site="chatgpt"), before)
        self.restart()
        self.assert_refused(call(self.r.advance, PID, reply_file=self.reply_file(T2), site="muse"), before)

    def final_for(self, send_nonce):
        return next(f for f in self.finals() if f["detail"] == "final:" + send_nonce)

    def recover(self, final, **over):
        """Operator recovery: record the consumed reply as a received message (file_log append)."""
        rec = {"kind": "message", "project_id": PID, "message_id": "m-rec-" + final["nonce"],
               "read_nonce": final["nonce"], "reply_to_nonce": final["detail"][len("final:"):],
               "sender": "chatgpt" if "chatgpt" in final.get("origin", "") else "muse",
               "origin": final.get("origin"), "turn_number": self.r._turn_number(PID) + 1,
               "content": final["content"], "status": "received"}
        rec.update(over)
        rec = {k: v for k, v in rec.items() if v is not None}
        path = os.path.join(self.tmp, "rec-%s.json" % rec["message_id"])
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(rec, handle)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return self.run.file_log.main(["append", "--log", self.r.log_path, "--record-file", path])

    def forge_consumption(self, send_nonce, site, content):
        """A durable final consumption as an earlier candidate left it (candidate 7 did not gate
        reads on the other site, G03, or sends, G01), crashed before its message."""
        self.run.file_log.append_record(self.r.log_path, {
            "kind": "adapter_op", "project_id": PID, "op": "read_latest", "nonce": "forged-" + send_nonce,
            "status": "ok", "mode": "native_host", "origin": ORIGINS[site], "content": content,
            "detail": "final:" + send_nonce})

    def status(self):
        return self.r._project(PID)["status"]


class RecoveryGateTests(_Gate):
    def test_G01_send_same_site_after_crash(self):
        self.send(T1, "chatgpt")
        self.crash_consume()
        before = self.snapshot()
        self.assert_refused(call(self.r.advance, PID, reply_file=self.reply_file(T2), site="chatgpt"), before)
        self.assertEqual(self.status(), "PAUSED")

    def test_G02_send_other_site_after_crash(self):
        self.send(T1, "chatgpt")
        self.crash_consume()
        before = self.snapshot()
        self.assert_refused(call(self.r.advance, PID, reply_file=self.reply_file(T2), site="muse"), before)

    def test_G03_read_other_site_after_crash(self):
        self.send(T1, "chatgpt")
        self.send(T2, "muse")
        self.crash_consume()
        before = self.snapshot()
        self.assert_refused(call(self.r.advance, PID, site="muse"), before)

    def test_G04_resume_after_crash(self):
        self.send(T1, "chatgpt")
        self.crash_consume()
        before = self.snapshot()
        self.assert_refused(call(self.r.resume, PID), before)
        self.assertEqual(self.status(), "PAUSED")

    def test_G05_send_after_refused_resume(self):
        self.send(T1, "chatgpt")
        self.crash_consume()
        before = self.snapshot()
        self.assert_refused(call(self.r.resume, PID), before)
        self.blocked_sends(before)

    def test_G06_gate_survives_repeated_restarts(self):
        self.send(T1, "chatgpt")
        self.crash_consume()
        before = self.snapshot()
        refs = None
        for _ in range(4):
            for attempt in (lambda: call(self.r.resume, PID),
                            lambda: call(self.r.advance, PID, reply_file=self.reply_file(T2), site="chatgpt"),
                            lambda: call(self.r.advance, PID, site="chatgpt"),
                            lambda: call(self.r.advance, PID, site="muse")):
                self.restart()
                result = attempt()
                self.assert_refused(result, before)
                refs = refs or result[1]["recovery"]
                self.assertEqual(result[1]["recovery"], refs)

    def test_G07_older_consumption_not_hidden_by_newer_transaction(self):
        self.send(T1, "chatgpt")
        x = self.intents()[-1]["nonce"]
        # A newer, complete chatgpt transaction (send_intent, send_success, "sent" message),
        # then a durable consumption of the reply to the OLDER send that was never recorded
        # (as an earlier candidate could leave it). The older consumption must still block.
        fl = self.run.file_log
        fl.send_intent(self.r.log_path, PID, "m-newer", "newer", _sha(T2), len(T2), extra={"site": "chatgpt"})
        fl.send_confirm(self.r.log_path, "m-newer", "sent")
        fl.append_record(self.r.log_path, {"kind": "message", "project_id": PID, "message_id": "m-newer",
                                           "send_nonce": "newer", "sender": "muse", "turn_number": 2,
                                           "content": T2, "status": "sent"})
        self.forge_consumption(x, "chatgpt", "SYNTH-REPLY-1")
        self.restart()
        before = self.snapshot()
        code, res = call(self.r.advance, PID, site="chatgpt")
        self.assert_refused((code, res), before)
        self.assertEqual([b.get("reply_to_nonce") for b in res["recovery"]], [x], res)

    def test_G08_multiple_unresolved_block_until_all_recovered(self):
        self.send(T1, "chatgpt")
        self.send(T2, "muse")
        x, y = [i["nonce"] for i in self.intents()]
        self.crash_consume()
        self.forge_consumption(y, "muse", "SYNTH-REPLY-2")
        self.restart()
        before = self.snapshot()
        code, res = call(self.r.resume, PID)
        self.assert_refused((code, res), before)
        self.assertEqual(sorted(b.get("reply_to_nonce") for b in res["recovery"]), sorted([x, y]))
        self.assertEqual(self.recover(self.final_for(x)), 0)
        self.restart()
        before = self.snapshot()
        code, res = call(self.r.resume, PID)
        self.assert_refused((code, res), before)
        self.assertEqual([b.get("reply_to_nonce") for b in res["recovery"]], [y])
        self.blocked_sends(before)
        self.assertEqual(self.recover(self.final_for(y)), 0)
        self.restart()
        self.assertEqual(call(self.r.resume, PID)[0], 0)
        self.assertEqual(call(self.r.advance, PID, site="chatgpt")[1].get("status"), "waiting_for_reply")
        self.assert_clean()

    def test_G09_unrelated_project_keeps_working(self):
        self.send(T1, "chatgpt")
        self.crash_consume()
        self.assertEqual(call(self.r.create, "other", OTHER)[0], 0)
        code, res = call(self.r.advance, OTHER, reply_file=self.reply_file("RC15-G-OTHER"), site="chatgpt")
        self.assertEqual((code, res.get("status")), (0, "sent"), res)
        code, res = call(self.r.advance, OTHER, site="chatgpt")
        self.assertEqual((code, res.get("status"), res.get("content")), (0, "next_round_needed", "SYNTH-OTHER"), res)
        self.restart()
        before = self.snapshot()
        self.assert_refused(call(self.r.advance, PID, reply_file=self.reply_file(T2), site="chatgpt"), before)

    def test_G10a_consumption_racing_the_next_send(self):
        self.send(T1, "chatgpt")
        before_intents = [i["nonce"] for i in self.intents()]
        s_ready, r_consumed, q = CTX.Event(), CTX.Event(), CTX.Queue()
        run_procs([CTX.Process(target=racing_send_worker,
                               args=(self.root, self.script, self.reply_file(T2), s_ready, r_consumed, q)),
                   CTX.Process(target=adapter_reader_worker, args=(self.root, self.script, s_ready, r_consumed, q))])
        res = {m[0]: m[1:] for m in (q.get(timeout=WAIT), q.get(timeout=WAIT))}
        self.assertEqual(res["reader"][0], True, res)                       # the reader consumed the reply
        self.assertEqual(res["sender"][:2], (1, "manual_recovery_required"), res)
        self.assertEqual(res["sender"][2], 0, res)                          # nothing dispatched
        self.assertEqual([i["nonce"] for i in self.intents()], before_intents)
        self.assertEqual(len(self.finals()), 1)

    def test_G10b_in_progress_reader_causes_no_spurious_pause(self):
        self.send(T1, "chatgpt")
        r_consumed, s_started, q = CTX.Event(), CTX.Event(), CTX.Queue()
        run_procs([CTX.Process(target=slow_recording_reader_worker,
                               args=(self.root, self.script, r_consumed, s_started, q)),
                   CTX.Process(target=second_orchestrator_worker,
                               args=(self.root, self.script, r_consumed, s_started, q))])
        res = {m[0]: m[1:] for m in (q.get(timeout=WAIT), q.get(timeout=WAIT))}
        self.assertEqual(res["slow"], (0, "next_round_needed"), res)
        self.assertEqual(res["second"], (0, "waiting_for_reply"), res)
        self.restart()
        self.assertEqual(self.status(), "DISCUSSING")
        self.assertEqual(len(self.messages("received")), 1)
        code, res2 = call(self.r.advance, PID, reply_file=self.reply_file(T2), site="chatgpt")
        self.assertEqual((code, res2.get("status")), (0, "sent"), res2)
        self.assert_clean()

    def test_G11_incorrect_recovery_records_do_not_clear(self):
        self.send(T1, "chatgpt")
        self.crash_consume()
        final = self.final_for(self.intents()[-1]["nonce"])
        wrong = {"wrong_project": dict(project_id=OTHER), "wrong_read_nonce": dict(read_nonce="r-other"),
                 "wrong_transaction": dict(reply_to_nonce="s-other"), "wrong_content": dict(content="SYNTH-WRONG"),
                 "wrong_origin": dict(origin=ORIGINS["muse"]), "missing_reply_to": dict(reply_to_nonce=None),
                 "missing_read_nonce": dict(read_nonce=None), "not_received": dict(status="sent")}
        for label, over in wrong.items():
            self.assertEqual(self.recover(final, message_id="m-bad-" + label, **over), 0, label)
            self.restart()
            before = self.snapshot()
            self.assert_refused(call(self.r.resume, PID), before)
            self.restart()
            self.assert_refused(call(self.r.advance, PID, reply_file=self.reply_file(T2), site="chatgpt"), before)

    def test_G12_correct_recovery_continues_exactly_once(self):
        self.send(T1, "chatgpt")
        self.crash_consume()
        final = self.final_for(self.intents()[-1]["nonce"])
        self.assertEqual(self.recover(final), 0)
        self.restart()
        self.assertEqual(call(self.r.resume, PID)[0], 0)
        self.assertEqual(self.status(), "DISCUSSING")
        code, res = call(self.r.advance, PID, site="chatgpt")      # the consumed reply is not replayed
        self.assertEqual((code, res.get("status")), (0, "waiting_for_reply"), res)
        self.send(T2, "chatgpt")
        code, res = call(self.r.advance, PID, site="chatgpt")
        self.assertEqual((code, res.get("status"), res.get("content"), res.get("turn_number")),
                         (0, "next_round_needed", "SYNTH-REPLY-2", 4), res)
        self.assertEqual(call(self.r.advance, PID, site="chatgpt")[1].get("status"), "waiting_for_reply")
        self.assertEqual([m["content"] for m in self.messages("received")], ["SYNTH-REPLY-1", "SYNTH-REPLY-2"])
        self.assertEqual(len(self.intents()), 2)
        self.assertEqual(len(self.finals()), 2)
        self.assert_clean()

    def test_G14_corruption_or_failed_write_never_clears(self):
        self.send(T1, "chatgpt")
        self.crash_consume()
        final = self.final_for(self.intents()[-1]["nonce"])
        before = self.snapshot()
        # (a) the recovery write fails: nothing recorded, still blocked
        real = self.run.file_log.append_record

        def failing(path, record):
            raise OSError("disk full (test)")
        self.run.file_log.append_record = failing
        try:
            self.assertEqual(self.recover(final), 1)
        finally:
            self.run.file_log.append_record = real
        self.restart()
        self.assert_refused(call(self.r.resume, PID), before)
        # (b) a correct record whose content was altered on disk afterwards
        self.assertEqual(self.recover(final), 0)
        with open(self.r.log_path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        rec = json.loads(lines[-1])
        rec["content"] = "SYNTH-TAMPERED"                 # stored hash left as it was
        lines[-1] = json.dumps(rec)
        with open(self.r.log_path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        self.restart()
        before = self.snapshot()
        self.assert_refused(call(self.r.resume, PID), before)
        self.assert_refused(call(self.r.advance, PID, reply_file=self.reply_file(T2), site="chatgpt"), before)
        # (c) a torn record (crash in the middle of a write): no success, nothing sent
        with open(self.r.log_path, "a", encoding="utf-8") as handle:
            handle.write('{"kind": "message", "project_id": "%s", "status": "rece' % PID)
        self.restart()
        for result in (call(self.r.resume, PID),
                       call(self.r.advance, PID, reply_file=self.reply_file(T2), site="chatgpt"),
                       call(self.r.advance, PID, site="chatgpt")):
            self.assertEqual(result[0], 1, result)
            self.assertNotIn(result[1].get("status"), ("resumed", "sent", "next_round_needed"), result)
        self.assertEqual(self.host().commands, [])
        with open(self.r.log_path, encoding="utf-8") as handle:
            self.assertEqual(sum('"send_intent"' in line for line in handle), 1)

    def test_S01_confirmed_send_crash_before_message(self):
        p = CTX.Process(target=crash_after_send_success_worker, args=(self.root, self.script, self.reply_file(T1)))
        run_procs([p])
        self.assertEqual(p.exitcode, 9)                    # delivered and confirmed, "sent" message not written
        self.restart()
        before = self.snapshot()
        code, res = call(self.r.advance, PID, site="chatgpt")
        self.assert_refused((code, res), before)
        intent = self.intents()[-1]
        self.assertEqual([(b.get("kind"), b.get("message_id")) for b in res["recovery"]],
                         [("unrecorded_confirmed_send", intent["message_id"])])
        self.assert_refused(call(self.r.resume, PID), before)
        # operator recovery: the delivered text, linked to the send (its hash must match the send's)
        for label, content in (("bad", "SYNTH-NOT-WHAT-WAS-SENT"), ("good", T1)):
            rec = {"kind": "message", "project_id": PID, "message_id": "m-rec-sent-" + label,
                   "send_nonce": intent["nonce"], "sender": "muse", "turn_number": 1, "content": content,
                   "status": "sent"}
            path = os.path.join(self.tmp, "sent-%s.json" % label)
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(rec, handle)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(self.run.file_log.main(["append", "--log", self.r.log_path, "--record-file", path]), 0)
            self.restart()
            if label == "bad":
                self.assert_refused(call(self.r.resume, PID), self.snapshot())
        self.assertEqual(call(self.r.resume, PID)[0], 0)
        code, res = call(self.r.advance, PID, site="chatgpt")
        self.assertEqual((code, res.get("status"), res.get("content")), (0, "next_round_needed", "SYNTH-REPLY-1"), res)
        self.assertEqual(len(self.intents()), 1)                 # never resent
        self.assert_clean()


class RecoveryIntegrityTests(_Gate):
    """Plus review of 51f6dca: rejected recovery attempts are audit history only."""

    def refused_with(self, reason):
        code, res = call(self.r.resume, PID)
        self.assertEqual((code, res.get("status")), (1, "manual_recovery_required"), res)
        self.assertIn(reason, [x["reason"] for x in res.get("rejected_recovery_records", [])], res)
        self.assertNotIn("SYNTH-", json.dumps(res))

    def continue_two_turns(self, first_turn):
        self.restart()
        code, res = call(self.r.resume, PID)
        self.assertEqual((code, res.get("status")), (0, "resumed"), res)
        code, res = call(self.r.advance, PID, reply_file=self.reply_file(T2), site="chatgpt")
        self.assertEqual((code, res.get("status"), res.get("turn_number")), (0, "sent", first_turn), res)
        code, res = call(self.r.advance, PID, site="chatgpt")
        self.assertEqual((code, res.get("status"), res.get("turn_number")),
                         (0, "next_round_needed", first_turn + 1), res)
        self.assertEqual([(m["turn_number"], m["content"]) for m in self.r._messages(PID)],
                         [(1, T1), (2, "SYNTH-REPLY-1"), (3, T2), (4, "SYNTH-REPLY-2")])
        self.assert_clean()

    def test_V01_wrong_turn_rejected_then_correct_turn(self):
        self.send(T1, "chatgpt")
        self.crash_consume()
        final = self.final_for(self.intents()[-1]["nonce"])
        for n, bad_turn in enumerate((99, 1, 0, 3)):
            self.assertEqual(self.recover(final, message_id="m-turn-%d" % n, turn_number=bad_turn), 0)
            self.restart()
            self.refused_with("wrong_turn")
            self.assertEqual(self.r._turn_number(PID), 1)
        self.assertEqual(self.recover(final, message_id="m-turn-ok", turn_number=2), 0)
        self.continue_two_turns(3)

    def test_V02_incorrect_then_correct_recovery(self):
        self.send(T1, "chatgpt")
        self.crash_consume()
        final = self.final_for(self.intents()[-1]["nonce"])
        self.assertEqual(self.recover(final, message_id="m-bad", content="SYNTH-WRONG"), 0)
        self.restart()
        self.refused_with("wrong_content")
        self.assertEqual(self.r._turn_number(PID), 1)               # the bad record is not counted
        self.assertEqual(self.recover(final, message_id="m-good"), 0)
        self.continue_two_turns(3)
        raw = [m["message_id"] for m in self.messages()]
        self.assertIn("m-bad", raw)                                  # kept as append-only history
        self.assertNotIn("m-bad", [m["message_id"] for m in self.r._messages(PID)])

    def test_V03_consumed_and_recovery_integrity_are_verified(self):
        self.send(T1, "chatgpt")
        self.crash_consume()
        final = self.final_for(self.intents()[-1]["nonce"])
        # (a) a recovery line whose stored hash does not match its content
        rec = {"kind": "message", "project_id": PID, "message_id": "m-badhash", "read_nonce": final["nonce"],
               "reply_to_nonce": final["detail"][len("final:"):], "sender": "chatgpt", "origin": final["origin"],
               "turn_number": 2, "content": final["content"], "status": "received",
               "content_sha256": "0" * 64, "content_len": len(final["content"]), "seq": 999, "ts": "x"}
        with open(self.r.log_path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(rec) + "\n")
        self.restart()
        self.refused_with("message_integrity_failed")
        # (b) the consumed record altered on disk (its stored hash left): never cleared
        with open(self.r.log_path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        i = next(k for k, l in enumerate(lines) if '"adapter_op"' in l and final["nonce"] in l)
        altered = json.loads(lines[i])
        altered["content"] = "SYNTH-ALTERED"
        lines[i] = json.dumps(altered)
        with open(self.r.log_path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines[:-1]) + "\n")             # drop the bad line again
        self.restart()
        code, res = call(self.r.resume, PID)
        self.assertEqual([b["kind"] for b in res.get("recovery", [])], ["consumption_integrity_failed"], res)
        for n, content in enumerate(("SYNTH-ALTERED", final["content"])):
            self.assertEqual(self.recover(dict(final, content=content), message_id="m-alt-%d" % n), 0)
            self.restart()
            self.refused_with("consumption_integrity_failed")
        # run.py recover refuses it too, with a content-free audit event and no message
        n_msgs = len(self.messages())
        code, res = call(self.r.recover, PID, final["seq"])
        self.assertEqual((code, res.get("status"), res.get("reason")),
                         (1, "recovery_refused", "consumption_integrity_failed"), res)
        self.assertEqual(len(self.messages()), n_msgs)
        self.assertIn("consumption_integrity_failed",
                      [x["reason"] for x in self.ledger() if x.get("kind") == "recovery_rejected"])

    def test_V04_second_recovery_of_the_same_item_not_counted(self):
        self.send(T1, "chatgpt")
        self.crash_consume()
        final = self.final_for(self.intents()[-1]["nonce"])
        self.assertEqual(self.recover(final, message_id="m-first"), 0)
        self.assertEqual(self.recover(final, message_id="m-again"), 0)     # same item, next turn
        self.restart()
        rejected = file_reasons = self.run.file_log.project_view(self.ledger(), PID)["rejected"]
        self.assertEqual([(x["message_id"], x["reason"]) for x in file_reasons],
                         [("m-again", "duplicate_recovery_record")], rejected)
        self.continue_two_turns(3)


class RecoveryCommandTests(RecoveryIntegrityTests):
    """run.py recover: the operator names the item; every field is derived."""
    test_V01_wrong_turn_rejected_then_correct_turn = None
    test_V02_incorrect_then_correct_recovery = None
    test_V03_consumed_and_recovery_integrity_are_verified = None
    test_V04_second_recovery_of_the_same_item_not_counted = None

    def recover_cmd(self, seq, content=None):
        args = {}
        if content is not None:
            path = os.path.join(self.tmp, "content-%d.txt" % seq)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)
            args["content_file"] = path
        self.restart()
        return call(self.r.recover, PID, seq, **args)

    def test_V05_wrong_sender_or_metadata_then_correct(self):
        self.send(T1, "chatgpt")
        self.crash_consume()
        final = self.final_for(self.intents()[-1]["nonce"])
        for label, over, reason in (("sender", dict(sender="muse"), "wrong_sender"),
                                    ("no-sender", dict(sender=None), "wrong_sender"),
                                    ("tx", dict(reply_to_nonce="s-other"), "wrong_transaction"),
                                    ("origin", dict(origin=ORIGINS["muse"]), "wrong_origin")):
            self.assertEqual(self.recover(final, message_id="m-bad-" + label, **over), 0)
            self.restart()
            self.refused_with(reason)
            self.assertEqual(self.r._turn_number(PID), 1)
        code, res = self.recover_cmd(final["seq"])
        self.assertEqual((code, res.get("status"), res.get("turn_number"), res.get("remaining")),
                         (0, "recovered", 2, []), res)
        got = [m for m in self.r._messages(PID) if m.get("status") == "received"]
        self.assertEqual([(m["sender"], m["origin"], m["read_nonce"], m["reply_to_nonce"], m["content"])
                          for m in got],
                         [("chatgpt", ORIGINS["chatgpt"], final["nonce"], final["detail"][6:], "SYNTH-REPLY-1")])
        self.assertNotIn("SYNTH-", json.dumps(res))
        self.continue_two_turns(3)

    def test_V06_two_concurrent_recover_calls(self):
        self.send(T1, "chatgpt")
        self.crash_consume()
        final = self.final_for(self.intents()[-1]["nonce"])
        barrier, q = CTX.Barrier(2), CTX.Queue()
        run_procs([CTX.Process(target=recover_worker, args=(self.root, self.script, final["seq"], barrier, q))
                   for _ in range(2)])
        results = sorted(q.get(timeout=WAIT) for _ in range(2))
        self.assertEqual(results, [(0, "recovered", None), (1, "recovery_refused", "no_open_item_at_ledger_seq")])
        self.restart()
        recovered = [m for m in self.messages() if m.get("recovered_from_seq") == final["seq"]]
        self.assertEqual(len(recovered), 1)
        self.assertEqual([x["reason"] for x in self.ledger() if x.get("kind") == "recovery_rejected"],
                         ["no_open_item_at_ledger_seq"])
        self.continue_two_turns(3)

    def test_V07_confirmed_send_recovery_references_and_direction(self):
        p = CTX.Process(target=crash_after_send_success_worker, args=(self.root, self.script, self.reply_file(T1)))
        run_procs([p])
        self.assertEqual(p.exitcode, 9)
        self.restart()
        intent = self.intents()[-1]
        base = {"kind": "message", "project_id": PID, "sender": "muse", "turn_number": 1, "content": T1,
                "status": "sent"}
        bad = {"wrong-send-nonce": dict(send_nonce="s-other"),
               "wrong-direction": dict(status="received", read_nonce=intent["nonce"], reply_to_nonce=intent["nonce"],
                                       origin=ORIGINS["chatgpt"], sender="chatgpt"),
               "wrong-sender": dict(send_nonce=intent["nonce"], sender="chatgpt"),
               "wrong-text": dict(send_nonce=intent["nonce"], content="SYNTH-NOT-SENT")}
        for label, over in bad.items():
            rec = dict(base, message_id="m-bad-" + label, **over)
            path = os.path.join(self.tmp, label + ".json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(rec, handle)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(self.run.file_log.main(["append", "--log", self.r.log_path, "--record-file", path]), 0)
            self.restart()
            code, res = call(self.r.resume, PID)
            self.assertEqual((code, res.get("status")), (1, "manual_recovery_required"), (label, res))
            self.assertEqual(self.r._turn_number(PID), 0, label)
        code, res = self.recover_cmd(intent["seq"])                       # no text given
        self.assertEqual((code, res.get("reason")), (1, "content_does_not_match_send"), res)
        code, res = self.recover_cmd(intent["seq"], "SYNTH-NOT-SENT")
        self.assertEqual((code, res.get("reason")), (1, "content_does_not_match_send"), res)
        code, res = self.recover_cmd(intent["seq"], T1)
        self.assertEqual((code, res.get("status"), res.get("turn_number")), (0, "recovered", 1), res)
        self.restart()
        self.assertEqual(call(self.r.resume, PID)[0], 0)
        code, res = call(self.r.advance, PID, site="chatgpt")
        self.assertEqual((code, res.get("status"), res.get("turn_number")), (0, "next_round_needed", 2), res)
        self.assertEqual(len(self.intents()), 1)                         # never resent
        self.assert_clean()

    def test_V08_several_items_in_sequence_and_round_limit(self):
        self.send(T1, "chatgpt")
        self.send(T2, "muse")
        x, y = [i["nonce"] for i in self.intents()]
        self.crash_consume()                                   # X consumed first ...
        self.forge_consumption(y, "muse", "SYNTH-REPLY-2")     # ... then Y
        fx, fy = self.final_for(x), self.final_for(y)
        # rejected attempts: noise, then the LATER item (Y) first by both paths
        for n, turn in enumerate((3, 50, 99)):
            self.assertEqual(self.recover(fy, message_id="m-noise-%d" % n, turn_number=turn,
                                          content="SYNTH-NOISE"), 0)
        self.assertEqual(self.recover(fy, message_id="m-raw-y-first"), 0)              # correct but out of order
        code, res = self.recover_cmd(fy["seq"])
        self.assertEqual((code, res.get("status"), res.get("reason")), (1, "recovery_refused", "out_of_order"), res)
        self.restart()
        view = self.run.file_log.project_view(self.ledger(), PID)
        self.assertEqual(view["effective"][-1]["turn_number"], 2)
        self.assertEqual(self.r._turn_number(PID), 2)
        self.assertEqual([b["reply_to_nonce"] for b in view["blockers"]], [x, y])     # recovery state unchanged
        self.assertEqual(view["next_recoverable"], fx["seq"])
        self.assertIn(("m-raw-y-first", "out_of_order"), [(z["message_id"], z["reason"]) for z in view["rejected"]])
        # chronological recovery: X (turn 3), then Y (turn 4); each exactly once
        for f, turn in ((fx, 3), (fy, 4)):
            code, res = self.recover_cmd(f["seq"])
            self.assertEqual((code, res.get("status"), res.get("turn_number")), (0, "recovered", turn), res)
        code, res = self.recover_cmd(fy["seq"])
        self.assertEqual((code, res.get("reason")), (1, "no_open_item_at_ledger_seq"), res)
        self.restart()
        self.assertEqual(call(self.r.resume, PID)[0], 0)
        code, res = call(self.r.advance, PID, reply_file=self.reply_file(T3), site="chatgpt")
        self.assertEqual((code, res.get("status"), res.get("turn_number")), (0, "sent", 5), res)
        code, res = call(self.r.advance, PID, site="chatgpt")
        self.assertEqual((code, res.get("status"), res.get("turn_number")), (0, "next_round_needed", 6), res)
        code, res = call(self.r.advance, PID, reply_file=self.reply_file("RC15-G-OTHER"), site="chatgpt")
        self.assertEqual((code, res.get("error")), (1, "round_cap_reached"), res)     # exactly at turn 6
        self.assertEqual([(m["turn_number"], m["content"]) for m in self.r._messages(PID)],
                         [(1, T1), (2, T2), (3, "SYNTH-REPLY-1"), (4, "SYNTH-REPLY-2"), (5, T3), (6, "SYNTH-REPLY-3")])
        self.assert_clean()


class RecoveryReferenceTests(RecoveryCommandTests):
    """Review of 8ebee52: the H07/H08 boundaries."""
    test_V05_wrong_sender_or_metadata_then_correct = None
    test_V06_two_concurrent_recover_calls = None
    test_V07_confirmed_send_recovery_references_and_direction = None
    test_V08_several_items_in_sequence_and_round_limit = None

    def confirmed_send(self, nonce, text, with_hash=True):
        """A confirmed send of the project whose "sent" message was never written
        (as S01 leaves it), optionally from an older ledger without a content hash."""
        fl = self.run.file_log
        fl.send_intent(self.r.log_path, PID, "m-" + nonce, nonce, _sha(text) if with_hash else None,
                       len(text), extra={"site": "chatgpt"})
        fl.send_confirm(self.r.log_path, "m-" + nonce, "sent")
        self.restart()
        return next(i for i in self.intents() if i["nonce"] == nonce)

    def append_raw(self, rec):
        path = os.path.join(self.tmp, rec["message_id"] + ".json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(rec, handle)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.run.file_log.main(["append", "--log", self.r.log_path, "--record-file", path]), 0)
        self.restart()

    def test_V09_send_without_content_hash_cannot_be_closed(self):
        intent = self.confirmed_send("s-nohash", T1, with_hash=False)
        self.assertNotIn("content_sha256", intent)
        self.append_raw({"kind": "message", "project_id": PID, "message_id": "m-raw-nohash",
                         "send_nonce": "s-nohash", "sender": "muse", "turn_number": 1,
                         "content": "SYNTH-ANY-TEXT", "status": "sent"})
        code, res = call(self.r.resume, PID)
        self.assertEqual((code, res.get("status")), (1, "manual_recovery_required"), res)
        self.assertEqual([b["kind"] for b in res["recovery"]], ["unverifiable_confirmed_send"], res)
        self.assertEqual(self.r._turn_number(PID), 0)
        code, res = self.recover_cmd(intent["seq"], T1)
        self.assertEqual((code, res.get("status"), res.get("reason")),
                         (1, "recovery_refused", "unverifiable_confirmed_send"), res)
        self.assertEqual(self.r._messages(PID), [])
        self.assertEqual(self.host().commands, [])

    def test_V10_conflicting_send_nonce_and_message_id(self):
        a = self.confirmed_send("s-a", T1)
        b = self.confirmed_send("s-b", T2)
        # each names one send by send_nonce and the OTHER by message_id, with the text of the
        # send_nonce side: neither may close either transaction
        self.append_raw({"kind": "message", "project_id": PID, "message_id": "m-s-b", "send_nonce": "s-a",
                         "sender": "muse", "turn_number": 1, "content": T1, "status": "sent"})
        self.append_raw({"kind": "message", "project_id": PID, "message_id": "m-s-a", "send_nonce": "s-b",
                         "sender": "muse", "turn_number": 1, "content": T2, "status": "sent"})
        view = self.run.file_log.project_view(self.ledger(), PID)
        self.assertEqual(view["effective"], [], view)
        self.assertEqual(sorted(b_["send_nonce"] for b_ in view["blockers"]), ["s-a", "s-b"])
        self.assertEqual([x["reason"] for x in view["rejected"]], ["conflicting_references"] * 2, view["rejected"])
        # recover then closes each with its own references, in ledger order
        for intent, text, turn in ((a, T1, 1), (b, T2, 2)):
            code, res = self.recover_cmd(intent["seq"], text)
            self.assertEqual((code, res.get("status"), res.get("turn_number")), (0, "recovered", turn), res)
        msgs = self.r._messages(PID)
        self.assertEqual([(m["send_nonce"], m["content"], m["turn_number"]) for m in msgs],
                         [("s-a", T1, 1), ("s-b", T2, 2)])
        self.assertEqual(call(self.r.resume, PID)[0], 0)
        self.assert_clean()


class RecoveryOrderTests(RecoveryReferenceTests):
    """Review of a1de590: unresolved items are recovered in authoritative event order."""
    test_V09_send_without_content_hash_cannot_be_closed = None
    test_V10_conflicting_send_nonce_and_message_id = None

    def raw_sent(self, intent, text, mid):
        self.append_raw({"kind": "message", "project_id": PID, "message_id": mid, "send_nonce": intent["nonce"],
                         "sender": "muse", "turn_number": self.r._turn_number(PID) + 1, "content": text,
                         "status": "sent"})

    def test_V11a_confirmed_send_then_consumed_reply(self):
        p = CTX.Process(target=crash_after_send_success_worker, args=(self.root, self.script, self.reply_file(T1)))
        run_procs([p])
        self.assertEqual(p.exitcode, 9)                        # A: delivered, its "sent" message missing
        self.restart()
        a = self.intents()[-1]
        self.forge_consumption(a["nonce"], "chatgpt", "SYNTH-REPLY-1")    # C: then its reply consumed
        self.restart()
        c = self.final_for(a["nonce"])
        self.assertEqual(self.recover(c, message_id="m-raw-c-first"), 0)
        self.restart()
        self.assertEqual(self.r._turn_number(PID), 0)
        code, res = self.recover_cmd(c["seq"])
        self.assertEqual((code, res.get("reason")), (1, "out_of_order"), res)
        code, res = self.recover_cmd(a["seq"], T1)
        self.assertEqual((code, res.get("status"), res.get("turn_number")), (0, "recovered", 1), res)
        code, res = self.recover_cmd(c["seq"])
        self.assertEqual((code, res.get("status"), res.get("turn_number")), (0, "recovered", 2), res)
        self.assertEqual([(m["status"], m["turn_number"]) for m in self.r._messages(PID)], [("sent", 1), ("received", 2)])
        self.assertEqual(call(self.r.resume, PID)[0], 0)
        self.assert_clean()

    def test_V11b_consumed_reply_then_confirmed_send(self):
        self.send(T1, "chatgpt")
        self.crash_consume()                                   # C: consumed first
        b = self.confirmed_send("s-later", T2)                 # B: delivered later, message missing
        c = self.final_for(self.intents()[0]["nonce"])
        self.raw_sent(b, T2, "m-raw-b-first")                  # raw path, later item first
        self.restart()
        code, res = self.recover_cmd(b["seq"], T2)             # recover path, later item first
        self.assertEqual((code, res.get("reason")), (1, "out_of_order"), res)
        self.assertEqual(self.r._turn_number(PID), 1)
        code, res = self.recover_cmd(c["seq"])
        self.assertEqual((code, res.get("status"), res.get("turn_number")), (0, "recovered", 2), res)
        code, res = self.recover_cmd(b["seq"], T2)
        self.assertEqual((code, res.get("status"), res.get("turn_number")), (0, "recovered", 3), res)
        self.assertEqual([(m["status"], m["content"]) for m in self.r._messages(PID)],
                         [("sent", T1), ("received", "SYNTH-REPLY-1"), ("sent", T2)])
        self.assertEqual(call(self.r.resume, PID)[0], 0)
        self.assert_clean()

    def test_V11c_event_order_not_send_intent_order(self):
        fl = self.run.file_log
        fl.send_intent(self.r.log_path, PID, "m-s-first", "s-first", _sha(T1), len(T1), extra={"site": "chatgpt"})
        fl.send_intent(self.r.log_path, PID, "m-s-second", "s-second", _sha(T2), len(T2), extra={"site": "muse"})
        fl.send_confirm(self.r.log_path, "m-s-second", "sent")     # the second intent is confirmed first
        fl.send_confirm(self.r.log_path, "m-s-first", "sent")
        self.restart()
        first, second = self.intents()
        code, res = self.recover_cmd(first["seq"], T1)
        self.assertEqual((code, res.get("reason")), (1, "out_of_order"), res)
        for intent, text, turn in ((second, T2, 1), (first, T1, 2)):
            code, res = self.recover_cmd(intent["seq"], text)
            self.assertEqual((code, res.get("status"), res.get("turn_number")), (0, "recovered", turn), res)
        self.assertEqual(call(self.r.resume, PID)[0], 0)

    def test_V12_order_cannot_be_established(self):
        self.send(T1, "chatgpt")
        self.crash_consume()
        final = self.final_for(self.intents()[-1]["nonce"])
        with open(self.r.log_path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        rec = json.loads(lines[1])
        rec["seq"] = 1                                         # a repeated sequence number
        lines[1] = json.dumps(rec)
        with open(self.r.log_path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        self.restart()
        code, res = call(self.r.resume, PID)
        self.assertEqual((code, res.get("status")), (1, "manual_recovery_required"), res)
        self.assertIn("recovery_order_unknown", [b["kind"] for b in res["recovery"]], res)
        code, res = self.recover_cmd(final["seq"])
        self.assertEqual((code, res.get("reason")), (1, "recovery_order_unknown"), res)
        self.assertEqual(self.recover(final, message_id="m-raw-unknown-order"), 0)
        self.restart()
        self.assertNotIn("m-raw-unknown-order", [m["message_id"] for m in self.r._messages(PID)])
        self.assertEqual(call(self.r.resume, PID)[0], 1)
        self.assertEqual(self.host().commands, [])


class AdapterEntryTests(_Gate):
    def test_E01_direct_adapter_calls_on_a_blocked_project(self):
        self.send(T1, "chatgpt")
        self.send(T2, "muse")
        self.crash_consume()
        before = self.snapshot()
        ad = self.r.adapter
        for site in ("chatgpt", "muse"):
            res = ad.send(site, "RC15-G-DIRECT", PID)
            self.assertEqual((res.get("ok"), res.get("error"), res.get("delivery")),
                             (False, "manual_recovery_required", "not_sent"), res)
            res = ad.read_latest(site, PID)
            self.assertEqual((res.get("ok"), res.get("error")), (False, "manual_recovery_required"), res)
            self.assertNotIn("content", res)
        self.assertEqual(self.host().commands, [])            # nothing dispatched, no Muse preflight either
        self.assertEqual(self.snapshot(), before)

    def test_E02_standalone_adapter_use_is_not_gated(self):
        self.send(T1, "chatgpt")
        self.crash_consume()                                   # PID is blocked
        ad = self.r.adapter
        self.assertTrue(ad.send("chatgpt", T3, "P-STANDALONE").get("ok"))   # no project record: diagnostics
        res = ad.read_latest("chatgpt", "P-STANDALONE")
        self.assertEqual((res.get("found"), res.get("content")), (True, "SYNTH-REPLY-3"), res)
        self.assertTrue(ad.send("chatgpt", T3, "").get("ok"))


class NormalRoundsTests(adv._Base):
    def test_G13_normal_three_rounds_no_spurious_pause(self):
        adv.AdvanceNativeTests.test_A01_three_rounds_through_advance(self)
        self.assertEqual(self.r._project(PID)["status"], "DISCUSSING")
        self.assertFalse([x for x in self.ledger() if x.get("kind") == "project_status"
                          and x.get("status") in ("PAUSED", "PAUSED_UNCERTAIN")])



class LockOrderTests(adv._Base):
    def test_L01_lock_order_and_no_nested_acquisition(self):
        sys.path.insert(0, os.path.join(self.root, "orchestrator"))
        import locking
        events, held = [], {}
        lock = threading.Lock()
        real_enter, real_release = locking.FileLock.__enter__, locking.FileLock.release

        def rank(path):
            if ".project-" in path:
                return 0
            if path.endswith(".tx.lock"):
                return 1
            return 2

        def enter(self_):
            tid = threading.get_ident()
            with lock:
                mine = held.setdefault(tid, [])
                events.append(("acquire", self_.lock_path, list(mine)))
            out = real_enter(self_)
            with lock:
                held[tid].append(self_.lock_path)
            return out

        def release(self_):
            tid = threading.get_ident()
            if self_._fd is not None:
                with lock:
                    if self_.lock_path in held.get(tid, []):
                        held[tid].remove(self_.lock_path)
            return real_release(self_)
        locking.FileLock.__enter__, locking.FileLock.release = enter, release
        try:
            adv.AdvanceNativeTests.test_A01_three_rounds_through_advance(self)
            # and a blocked project: resume and send refused by the gate
            self.run.file_log.append_record(self.r.log_path, {
                "kind": "adapter_op", "project_id": PID, "op": "read_latest", "nonce": "forged-l01",
                "status": "ok", "mode": "native_host", "origin": ORIGINS["chatgpt"], "content": "SYNTH-L01",
                "detail": "final:" + self.intents()[-1]["nonce"]})
            call(self.r.resume, PID)
            call(self.r.advance, PID, reply_file=self.reply_file(T2), site="muse")
            call(self.r.advance, PID, site="chatgpt")
        finally:
            locking.FileLock.__enter__, locking.FileLock.release = real_enter, real_release
        self.assertTrue(events)
        for _, path, outer in events:
            self.assertNotIn(path, outer, "lock taken twice: %s" % path)
            for o in outer:
                self.assertLess(rank(o), rank(path), "order: %s taken while holding %s" % (path, o))
        self.assertTrue(any(rank(p) == 0 for _, p, _ in events) or os.environ.get("RUN_SOURCE"),
                        "run.py takes the project lock")


def run_named(source, names):
    out = {}
    for name in names:
        proc = subprocess.run([sys.executable, os.path.abspath(__file__), name], capture_output=True, text=True,
                              timeout=600, env=dict(os.environ, RUN_SOURCE=source))
        out[name] = (proc.returncode == 0, proc.stdout + proc.stderr)
    return out


def _extract(zip_path, dest):
    with zipfile.ZipFile(zip_path) as zf:
        for n in zf.namelist():
            if n.split("/")[0] in ("orchestrator", "transport", "approvals") and not n.endswith("/"):
                zf.extract(n, dest)


# Must FAIL on candidate 7 (the confirmed bypasses), with a marker of the defect.
C7_DETECTING = {
    "RecoveryGateTests.test_G01_send_same_site_after_crash": "'sent'",
    "RecoveryGateTests.test_G02_send_other_site_after_crash": "'sent'",
    "RecoveryGateTests.test_G03_read_other_site_after_crash": "next_round_needed",
    "RecoveryGateTests.test_G04_resume_after_crash": "resumed",
    "RecoveryGateTests.test_G05_send_after_refused_resume": "resumed",
    "RecoveryGateTests.test_G06_gate_survives_repeated_restarts": "resumed",
    "RecoveryGateTests.test_G07_older_consumption_not_hidden_by_newer_transaction": "next_round_needed",
    "RecoveryGateTests.test_G08_multiple_unresolved_block_until_all_recovered": "resumed",
    "RecoveryGateTests.test_G10a_consumption_racing_the_next_send": "'sent'",
    "RecoveryGateTests.test_G10b_in_progress_reader_causes_no_spurious_pause": "manual_recovery_required",
    "RecoveryGateTests.test_G11_incorrect_recovery_records_do_not_clear": "resumed",
    "RecoveryGateTests.test_S01_confirmed_send_crash_before_message": "next_round_needed",
    "AdapterEntryTests.test_E01_direct_adapter_calls_on_a_blocked_project": "message_sent",
}


@unittest.skipIf(os.environ.get("RUN_SOURCE"), "controls run against the repository package only")
class PositiveControlCandidate7(unittest.TestCase):
    def test_candidate_7_bypasses_are_detected(self):
        if not os.path.isfile(C7_ZIP):
            self.skipTest("candidate 7 ZIP not present (release directory)")
        tmp = tempfile.mkdtemp(prefix="c8-c7-")
        try:
            _extract(C7_ZIP, tmp)
            res = run_named(tmp, list(C7_DETECTING))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        missed = {n: out[-1500:] for n, (ok, out) in res.items() if ok or C7_DETECTING[n] not in out}
        self.assertEqual(missed, {})


# One part of the gate removed at a time: (file, anchor, replacement, test that must FAIL, marker).
MUTATIONS = {
    "send_guard_removed": [
        ("orchestrator/run.py", "        blockers = self._recovery_blockers(project_id)  # gate: advance\n",
         "        blockers = [] if reply_file else self._recovery_blockers(project_id)  # gate: advance\n"),
        ("transport/adapter.py", "            blockers = self._recovery_blockers(project_id)  # gate: send (early)\n",
         "            blockers = []  # gate: send (early)\n"),
        ("transport/adapter.py", "                blockers = self._recovery_blockers(project_id)  # gate: send (atomic)\n",
         "                blockers = []  # gate: send (atomic)\n"),
        "RecoveryGateTests.test_G01_send_same_site_after_crash", "'sent'"],
    "atomic_send_check_removed": [
        ("transport/adapter.py", "                blockers = self._recovery_blockers(project_id)  # gate: send (atomic)\n",
         "                blockers = []  # gate: send (atomic)\n"),
        "RecoveryGateTests.test_G10a_consumption_racing_the_next_send", "'sent'"],
    "read_guard_removed": [
        ("orchestrator/run.py", "        blockers = self._recovery_blockers(project_id)  # gate: advance\n",
         "        blockers = self._recovery_blockers(project_id) if reply_file else []  # gate: advance\n"),
        ("transport/adapter.py", "            blockers = self._recovery_blockers(project_id)  # gate: read (early)\n",
         "            blockers = []  # gate: read (early)\n"),
        ("transport/adapter.py", "            blockers = self._recovery_blockers(project_id)  # gate: read (atomic)\n",
         "            blockers = []  # gate: read (atomic)\n"),
        "RecoveryGateTests.test_G03_read_other_site_after_crash", "next_round_needed"],
    "adapter_early_checks_removed": [
        ("transport/adapter.py", "            blockers = self._recovery_blockers(project_id)  # gate: send (early)\n",
         "            blockers = []  # gate: send (early)\n"),
        ("transport/adapter.py", "            blockers = self._recovery_blockers(project_id)  # gate: read (early)\n",
         "            blockers = []  # gate: read (early)\n"),
        "AdapterEntryTests.test_E01_direct_adapter_calls_on_a_blocked_project", "health"],
    "recovery_turn_check_removed": [
        ("orchestrator/file_log.py", "                elif rec.get(\"turn_number\") != turn + 1:\n",
         "                elif False:\n"),
        "RecoveryIntegrityTests.test_V01_wrong_turn_rejected_then_correct_turn", "resumed"],
    "recovery_integrity_check_removed": [
        ("orchestrator/file_log.py",
         "    return isinstance(content, str) and rec.get(\"content_sha256\") == _content_hash(content) \\\n"
         "        and rec.get(\"content_len\") == len(content)\n",
         "    return isinstance(content, str)\n"),
        "RecoveryIntegrityTests.test_V03_consumed_and_recovery_integrity_are_verified", "resumed"],
    "rejected_records_counted_as_messages": [
        ("orchestrator/run.py", "        return file_log.project_view(self._records(), project_id)[\"effective\"]\n",
         "        return [m for m in self._records() if m.get(\"kind\") == \"message\" "
         "and m.get(\"project_id\") == project_id]\n"),
        "RecoveryIntegrityTests.test_V02_incorrect_then_correct_recovery", "!= 1"],
    "recovery_sender_check_removed": [
        ("orchestrator/file_log.py",
         "                elif _expected_sender(key, item) is None or rec.get(\"sender\") != _expected_sender(key, item):  # sender check\n",
         "                elif False:  # sender check\n"),
        "RecoveryCommandTests.test_V05_wrong_sender_or_metadata_then_correct", "resumed"],
    "unverifiable_send_closable": [
        ("orchestrator/file_log.py",
         "                    \"kind\": \"unrecorded_confirmed_send\" if intent.get(\"content_sha256\")\n"
         "                    else \"unverifiable_confirmed_send\", \"site\": intent.get(\"site\"),\n",
         "                    \"kind\": \"unrecorded_confirmed_send\", \"site\": intent.get(\"site\"),\n"),
        "RecoveryReferenceTests.test_V09_send_without_content_hash_cannot_be_closed", "resumed"],
    "conflicting_reference_check_removed": [
        ("orchestrator/file_log.py",
         "                    conflict = by_mid is not None and by_mid.get(\"nonce\") != rec.get(\"send_nonce\")\n",
         "                    conflict = False\n"),
        "RecoveryReferenceTests.test_V10_conflicting_send_nonce_and_message_id", "!= []"],
    "ordering_guard_removed": [
        ("orchestrator/file_log.py",
         "                elif key != next(iter(open_items)):  # ordering guard: only the earliest open item\n",
         "                elif False:  # ordering guard: only the earliest open item\n"),
        ("orchestrator/run.py", "        if view[\"next_recoverable\"] != ledger_seq:  # ordering guard (recover)\n",
         "        if False:  # ordering guard (recover)\n"),
        "RecoveryCommandTests.test_V08_several_items_in_sequence_and_round_limit", "no_open_item_at_ledger_seq"],
    "recover_ordering_guard_only_removed": [
        ("orchestrator/run.py", "        if view[\"next_recoverable\"] != ledger_seq:  # ordering guard (recover)\n",
         "        if False:  # ordering guard (recover)\n"),
        "RecoveryOrderTests.test_V11b_consumed_reply_then_confirmed_send", "written_record_not_accepted"],
    "resume_guard_removed": [
        ("orchestrator/run.py", "        blockers = self._recovery_blockers(project_id)  # gate: resume\n",
         "        blockers = []  # gate: resume\n"),
        "RecoveryGateTests.test_G04_resume_after_crash", "resumed"],
    "project_scope_reduced_to_latest_site_transaction": [
        ("orchestrator/file_log.py", "    scope = list(open_items.values())  # project-wide: every unresolved item of the project\n",
         "    scope = [i for i in open_items.values() if i['_latest_on_site']]  # project-wide: every unresolved item of the project\n"),
        "RecoveryGateTests.test_G07_older_consumption_not_hidden_by_newer_transaction", "next_round_needed"],
    "recovery_content_check_removed": [
        ("orchestrator/file_log.py",
         "                elif item[\"_hash\"] is not None and _content_hash(rec[\"content\"]) != item[\"_hash\"]:  # recovery content check\n",
         "                elif False:  # recovery content check\n"),
        "RecoveryGateTests.test_G11_incorrect_recovery_records_do_not_clear", "resumed"],
    "project_lock_removed": [
        ("orchestrator/run.py", "        return FileLock(self.log_path + \".project-%s.lock\" % key, timeout=PROJECT_LOCK_TIMEOUT)\n",
         "        import contextlib\n        return contextlib.nullcontext()\n"),
        "RecoveryGateTests.test_G10b_in_progress_reader_causes_no_spurious_pause", "manual_recovery_required"],
}


@unittest.skipIf(os.environ.get("RUN_SOURCE"), "controls run against the repository package only")
class MutationRecoveryGate(unittest.TestCase):
    def test_each_removed_part_is_detected(self):
        survived = {}
        for label, spec in MUTATIONS.items():
            edits, test, marker = spec[:-2], spec[-2], spec[-1]
            tmp = tempfile.mkdtemp(prefix="c8-mut-")
            try:
                for d in ("orchestrator", "transport", "approvals"):
                    shutil.copytree(os.path.join(PKG, d), os.path.join(tmp, d),
                                    ignore=shutil.ignore_patterns("__pycache__", "state", "*.exe", "extension",
                                                                  "native_host"))
                for rel, old, new in edits:
                    path = os.path.join(tmp, rel)
                    with open(path, encoding="utf-8") as handle:
                        src = handle.read().replace("\r\n", "\n")
                    self.assertEqual(src.count(old), 1, "mutation anchor %s in %s" % (label, rel))
                    with open(path, "w", encoding="utf-8") as handle:
                        handle.write(src.replace(old, new))
                (passed, output), = run_named(tmp, [test]).values()
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            if passed or marker not in output:
                survived[label] = (test, passed, output[-1500:])
        self.assertEqual(survived, {}, "mutations not detected")


if __name__ == "__main__":
    unittest.main()
