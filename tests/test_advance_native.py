"""RC15 candidate 7: run.py Runner.advance() in native_host mode, end to end.

The real Runner, the real Adapter, the real ledger (file_log) and locks run on a
temporary skill root. Only the native host round trip is replaced by a synthetic
host: Adapter._write_command hands the command to it and Adapter._wait_outbox
returns its receipt. The synthetic host answers like the extension does: a send
is confirmed (send_result, delivery message_sent); a read returns the reply on
that site's page, linked (reply_to_nonce) to the project's latest send there.

    A01 three consecutive rounds through advance (send with --reply-file, read
        without), ChatGPT -> Muse -> ChatGPT: send receipts, reply attribution,
        turn progression, verify_log ok, no duplicate messages
    A02 a streaming reply does not advance the collaboration; the final reply
        of the same transaction is recorded once
    A03 two different transactions whose replies have identical text are two
        rounds (not "already recorded" because the content hashes match)
    A04 a crash after the durable consumption and before the received message:
        the next advance stops (PAUSED, manual_recovery_required, exit 1) instead
        of waiting silently; nothing is replayed or resent; after the operator
        records the reply by hand the project continues

RUN_SOURCE=<package root> runs the tests against another package (its
orchestrator/, transport/ and approvals/). The PositiveControl class runs A01
against candidate 6 from its ZIP and requires it to FAIL with the duplicate-nonce
defect; the Mutation class removes each candidate 7 run.py correction (send-side
nonce, read-side nonce, streaming guard, transaction-based dedup, recovery
check; candidate 8: the recovery-gate mutations are in test_recovery_gate.py) and
requires the matching test to FAIL. Synthetic data only.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import multiprocessing as mp
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
RUN_SOURCE = os.environ.get("RUN_SOURCE") or PKG
C6_ZIP = os.path.join(PKG, "candidate", "rc15", "rc15-candidate-6-5cd8cf5.zip")
CTX = mp.get_context("spawn")
WAIT = 60
ORIGINS = {"chatgpt": "https://chatgpt.com", "muse": "https://muse.ai"}
SENDER = {"chatgpt": "chatgpt", "muse": "muse"}
PID = "P-ADV"


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def make_root(source=RUN_SOURCE):
    root = tempfile.mkdtemp(prefix="c7-advance-")
    for d in ("orchestrator", "transport", "approvals"):
        shutil.copytree(os.path.join(source, d), os.path.join(root, d),
                        ignore=shutil.ignore_patterns("__pycache__", "state", "*.exe", "extension", "native_host"))
    return root


class SyntheticHost:
    """Answers the adapter's commands like the extension would.

    script: {sha256(send text): [(reply text, streaming), ...]}; the n-th read of
    a transaction returns the n-th entry (the last one repeats). The page's
    latest user message is the project's latest send on that site, so the reply
    names that send (reply_to_nonce), taken from the ledger: a restarted process
    sees the same page."""

    def __init__(self, run, ad, script):
        self.run, self.ad, self.script = run, ad, script
        self.pending, self.reads = {}, {}
        self.commands = []                 # every command dispatched to the "host" (type, site)

    def write(self, cmd):
        self.commands.append((cmd["type"], cmd.get("site")))
        self.pending[cmd["nonce"]] = cmd

    def wait(self, nonce, timeout):
        cmd = self.pending.pop(nonce)
        site, kind = cmd["site"], cmd["type"]
        if kind == "health":
            env = {"type": "health_result", "nonce": nonce, "ok": True, "composer_found": True,
                   "document_readiness_verified": True, "origin": ORIGINS[site]}
        elif kind == "send":
            env = {"type": "send_result", "nonce": nonce, "ok": True, "delivery": "message_sent",
                   "message_id": "dom-" + nonce, "origin": ORIGINS[site]}
        elif kind == "read_latest":
            intents = [r for r in self.run.file_log.read_records(self.ad.log_path)
                       if r.get("kind") == "send_intent" and r.get("site") == site
                       and r.get("project_id") == cmd.get("session_id")]
            if not intents:
                env = {"type": "read_result", "nonce": nonce, "found": False}
            else:
                last = intents[-1]
                seq = self.script[last["content_sha256"]]
                i = self.reads.get(last["nonce"], 0)
                self.reads[last["nonce"]] = i + 1
                content, streaming = seq[min(i, len(seq) - 1)]
                env = {"type": "read_result", "nonce": nonce, "found": True, "content": content,
                       "reply_to_nonce": last["nonce"], "streaming": streaming, "origin": ORIGINS[site]}
        else:
            raise AssertionError("unexpected command %r" % kind)
        return {"direction": "extension_to_coordinator", "envelope": env}


def runner(root, script):
    """The real run.py Runner (native_host) of the package under root, host synthetic."""
    for sub in ("approvals", "transport", "orchestrator"):
        p = os.path.join(root, sub)
        if p not in sys.path:
            sys.path.insert(0, p)
    spec = importlib.util.spec_from_file_location("run_adv_%d" % os.getpid(),
                                                  os.path.join(root, "orchestrator", "run.py"))
    run = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run)
    r = run.Runner(root, mode="native_host")
    host = SyntheticHost(run, r.adapter, script)
    r.adapter.native_host_connected = lambda: True
    r.adapter._write_command = host.write
    r.adapter._wait_outbox = host.wait
    return run, r


def call(fn, *args, **kw):
    """Run one Runner command; (exit code, last JSON line printed)."""
    with contextlib.redirect_stdout(io.StringIO()) as out:
        code = fn(*args, **kw)
    lines = out.getvalue().strip().splitlines()
    return code, (json.loads(lines[-1]) if lines else {})


def crash_after_consume_worker(root, script):
    """advance (read) that dies right after the adapter's durable consumption record."""
    run, r = runner(root, script)
    real = run.file_log.append_record

    def die_after_final(path, record):
        out = real(path, record)
        if str(record.get("detail", "")).startswith("final:"):
            os._exit(9)
        return out
    run.file_log.append_record = die_after_final
    call(r.advance, PID, site="chatgpt")


class _Base(unittest.TestCase):
    def setUp(self):
        self.root = make_root()
        self.tmp = tempfile.mkdtemp(prefix="c7-advance-files-")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def start(self, script):
        self.script = script
        self.run, self.r = runner(self.root, script)
        code, res = call(self.r.create, "synthetic topic", PID)
        self.assertEqual((code, res.get("status")), (0, "created"), res)

    def reply_file(self, text):
        path = os.path.join(self.tmp, "reply-%s.txt" % _sha(text)[:12])
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def send(self, text, site):
        code, res = call(self.r.advance, PID, reply_file=self.reply_file(text), site=site)
        self.assertEqual((code, res.get("status")), (0, "sent"), res)
        return res

    def read(self, site):
        return call(self.r.advance, PID, site=site)

    def ledger(self):
        return self.run.file_log.read_records(self.r.log_path)

    def messages(self, status=None):
        return [x for x in self.ledger() if x.get("kind") == "message" and x.get("project_id") == PID
                and (status is None or x.get("status") == status)]

    def intents(self):
        return [x for x in self.ledger() if x.get("kind") == "send_intent"]

    def finals(self):
        return [x for x in self.ledger() if x.get("kind") == "adapter_op" and x.get("op") == "read_latest"
                and str(x.get("detail", "")).startswith("final:")]

    def assert_clean(self):
        v = self.run.file_log.verify_log(self.r.log_path)
        self.assertTrue(v["ok"], v)
        ids = [m["message_id"] for m in self.messages()]
        self.assertEqual(len(ids), len(set(ids)), ids)
        self.assertEqual(len(self.finals()), len({f["detail"] for f in self.finals()}))


class AdvanceNativeTests(_Base):
    def test_A01_three_rounds_through_advance(self):
        rounds = [("chatgpt", "RC15-A01-ROUND-1", "SYNTH-CHATGPT-1"),
                  ("muse", "RC15-A01-ROUND-2", "SYNTH-MUSE-2"),
                  ("chatgpt", "RC15-A01-ROUND-3", "SYNTH-CHATGPT-3")]
        self.start({_sha(t): [(reply, False)] for _, t, reply in rounds})
        for n, (site, text, reply) in enumerate(rounds):
            sent = self.send(text, site)
            self.assertEqual(sent["turn_number"], 2 * n + 1)
            code, res = self.read(site)
            self.assertEqual((code, res.get("status"), res.get("content"), res.get("sender"), res.get("turn_number")),
                             (0, "next_round_needed", reply, SENDER[site], 2 * n + 2), res)
            code, res = self.read(site)                        # polling again: same transaction, nothing new
            self.assertEqual((code, res.get("status")), (0, "waiting_for_reply"), res)
            intent = self.intents()[-1]
            self.assertEqual((intent["site"], intent["content_sha256"]), (site, _sha(text)))
            # send receipt: the confirmed send of this round, referenced by its message
            self.assertIn(intent["message_id"], [x["message_id"] for x in self.ledger() if x.get("kind") == "send_success"])
            out = self.messages("sent")[-1]
            self.assertEqual((out["message_id"], out["send_nonce"], out["content"]),
                             (intent["message_id"], intent["nonce"], text))
            # reply attribution: the received message is the consumption of THIS round's send
            got = self.messages("received")[-1]
            final = self.finals()[-1]
            self.assertEqual(final["detail"], "final:" + intent["nonce"])
            self.assertEqual((got["read_nonce"], got["reply_to_nonce"], got["sender"], got["origin"], got["content"]),
                             (final["nonce"], intent["nonce"], SENDER[site], ORIGINS[site], reply))
        self.assertEqual([m["turn_number"] for m in self.messages()], [1, 2, 3, 4, 5, 6])
        self.assertEqual([m["status"] for m in self.messages()], ["sent", "received"] * 3)
        self.assertEqual(len(self.intents()), 3)
        self.assert_clean()

    def test_A02_streaming_reply_does_not_advance(self):
        text = "RC15-A02-ROUND-1"
        self.start({_sha(text): [("SYNTH-PART", True), ("SYNTH-PART-LONGER", True), ("SYNTH-FINAL", False)]})
        self.send(text, "chatgpt")
        for _ in range(2):
            code, res = self.read("chatgpt")
            self.assertEqual((code, res.get("status")), (0, "waiting_for_reply"), res)
            self.assertNotIn("content", res)
        self.assertEqual(self.messages("received"), [])
        self.assertEqual(self.run.file_log.read_records(self.r.log_path)[-1].get("kind"), "adapter_op")
        code, res = self.read("chatgpt")
        self.assertEqual((code, res.get("status"), res.get("content"), res.get("turn_number")),
                         (0, "next_round_needed", "SYNTH-FINAL", 2), res)
        code, res = self.read("chatgpt")
        self.assertEqual(res.get("status"), "waiting_for_reply", res)
        self.assertEqual([m["content"] for m in self.messages("received")], ["SYNTH-FINAL"])
        self.assert_clean()

    def test_A03_identical_reply_text_in_two_transactions(self):
        t1, t2 = "RC15-A03-ROUND-1", "RC15-A03-ROUND-2"
        self.start({_sha(t1): [("SYNTH-AGREED", False)], _sha(t2): [("SYNTH-AGREED", False)]})
        self.send(t1, "chatgpt")
        self.assertEqual(self.read("chatgpt")[1].get("turn_number"), 2)
        self.send(t2, "chatgpt")
        code, res = self.read("chatgpt")
        self.assertEqual((code, res.get("status"), res.get("turn_number")), (0, "next_round_needed", 4), res)
        got = self.messages("received")
        self.assertEqual([m["content"] for m in got], ["SYNTH-AGREED"] * 2)
        self.assertEqual([m["reply_to_nonce"] for m in got], [x["nonce"] for x in self.intents()])
        self.assertEqual(self.read("chatgpt")[1].get("status"), "waiting_for_reply")
        self.assert_clean()

    def test_A04_crash_after_consumption_stops_for_manual_recovery(self):
        text = "RC15-A04-ROUND-1"
        script = {_sha(text): [("SYNTH-A04-REPLY", False)]}
        self.start(script)
        self.send(text, "chatgpt")
        p = CTX.Process(target=crash_after_consume_worker, args=(self.root, script))
        p.start()
        p.join(WAIT)
        if p.is_alive():
            p.terminate()
            p.join(5)
            self.fail("crash worker did not finish within %ss" % WAIT)
        self.assertEqual(p.exitcode, 9)                    # consumed durably, crashed before the message
        intents_before = [x["nonce"] for x in self.intents()]
        run, r = runner(self.root, script)                 # restart
        self.run, self.r = run, r
        code, res = self.read("chatgpt")
        self.assertEqual((code, res.get("status")), (1, "manual_recovery_required"), res)
        self.assertEqual([b.get("reply_to_nonce") for b in res["recovery"]], [intents_before[-1]], res)
        self.assertNotIn("content", res)                   # not replayed
        self.assertEqual(r._project(PID)["status"], "PAUSED")
        code, res = self.read("chatgpt")                   # stays stopped; never silent
        self.assertEqual((code, res.get("status")), (1, "manual_recovery_required"), res)
        # candidate 8: resume is refused until the reply is recovered (candidate 7's
        # A04 expected resume to succeed here; see tests/test_recovery_gate.py G04)
        code, res = call(r.resume, PID)
        self.assertEqual((code, res.get("status")), (1, "manual_recovery_required"), res)
        code, res = self.read("chatgpt")
        self.assertEqual((code, res.get("status")), (1, "manual_recovery_required"), res)
        self.assertEqual([x["nonce"] for x in self.intents()], intents_before)   # nothing resent
        self.assertEqual(self.messages("received"), [])
        self.assertEqual(len(self.finals()), 1)
        self.assert_clean()
        # manual recovery as instructed: the operator records the consumed reply
        final = self.finals()[0]
        rec = {"kind": "message", "project_id": PID, "message_id": "m-" + final["nonce"],
               "read_nonce": final["nonce"], "reply_to_nonce": intents_before[-1], "sender": "chatgpt",
               "origin": ORIGINS["chatgpt"], "turn_number": 2, "content": final["content"], "status": "received"}
        path = os.path.join(self.tmp, "recovered.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(rec, handle)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(run.file_log.main(["append", "--log", r.log_path, "--record-file", path]), 0)
        self.assertEqual(call(r.resume, PID)[0], 0)
        code, res = self.read("chatgpt")
        self.assertEqual((code, res.get("status")), (0, "waiting_for_reply"), res)
        self.assert_clean()


def run_named(source, names):
    """Run named AdvanceNativeTests against another package. {name: (passed, output)}."""
    out = {}
    for name in names:
        proc = subprocess.run([sys.executable, os.path.abspath(__file__), "AdvanceNativeTests." + name],
                              capture_output=True, text=True, timeout=300, env=dict(os.environ, RUN_SOURCE=source))
        out[name] = (proc.returncode == 0, proc.stdout + proc.stderr)
    return out


@unittest.skipIf(os.environ.get("RUN_SOURCE"), "controls run against the repository package only")
class PositiveControlCandidate6(unittest.TestCase):
    """Candidate 6's run.py + adapter + ledger must FAIL A01 with the duplicate-nonce defect."""

    def test_candidate_6_advance_raises_duplicate_nonce(self):
        if not os.path.isfile(C6_ZIP):
            self.skipTest("candidate 6 ZIP not present (release directory)")
        tmp = tempfile.mkdtemp(prefix="c7-adv-c6-")
        try:
            with zipfile.ZipFile(C6_ZIP) as zf:
                for n in zf.namelist():
                    if n.split("/")[0] in ("orchestrator", "transport", "approvals") and not n.endswith("/"):
                        zf.extract(n, tmp)
            (passed, output), = run_named(tmp, ["test_A01_three_rounds_through_advance"]).values()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self.assertFalse(passed, output[-2000:])
        self.assertIn("duplicate nonce", output, output[-2000:])


# Each candidate 7 run.py correction, removed one at a time (anchor -> mutated text),
# with the test that must then FAIL and a marker of the defect in its output.
MUTATIONS = {
    "send_nonce_fix_reverted": ('                "send_nonce": res["nonce"],\n', '                "nonce": res["nonce"],\n',
                                "test_A01_three_rounds_through_advance", "duplicate nonce"),
    "read_nonce_fix_reverted": ('            "read_nonce": res.get("nonce"),\n', '            "nonce": res.get("nonce"),\n',
                                "test_A01_three_rounds_through_advance", "duplicate nonce"),
    "streaming_guard_removed": ('        if res.get("streaming"):\n', '        if False:\n',
                                "test_A02_streaming_reply_does_not_advance", "SYNTH-PART"),
    "transaction_dedup_by_hash": ('        if self._reply_recorded(project_id, reply_to, res):\n',
                                  '        if self._reply_recorded(project_id, None, res):\n',
                                  "test_A03_identical_reply_text_in_two_transactions", "latest reply already recorded"),
    # candidate 8: the site-specific recovery check of candidate 7 is replaced by the project-wide
    # gate; its mutations (send, atomic send, read, resume, scope, validation, project lock) are in
    # tests/test_recovery_gate.py (MutationRecoveryGate).
}


@unittest.skipIf(os.environ.get("RUN_SOURCE"), "controls run against the repository package only")
class MutationRunCorrectionsRemoved(unittest.TestCase):
    def test_each_correction_removed_is_detected(self):
        with open(os.path.join(PKG, "orchestrator", "run.py"), encoding="utf-8") as handle:
            src = handle.read().replace("\r\n", "\n")
        survived = {}
        for label, (old, new, test, marker) in MUTATIONS.items():
            self.assertEqual(src.count(old), 1, "mutation anchor %s" % label)
            tmp = tempfile.mkdtemp(prefix="c7-adv-mut-")
            try:
                for d in ("orchestrator", "transport", "approvals"):
                    shutil.copytree(os.path.join(PKG, d), os.path.join(tmp, d),
                                    ignore=shutil.ignore_patterns("__pycache__", "state", "*.exe", "extension",
                                                                  "native_host"))
                with open(os.path.join(tmp, "orchestrator", "run.py"), "w", encoding="utf-8") as handle:
                    handle.write(src.replace(old, new))
                (passed, output), = run_named(tmp, [test]).values()
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            if passed or marker not in output:
                survived[label] = (test, passed, output[-1500:])
        self.assertEqual(survived, {}, "mutations not detected")


if __name__ == "__main__":
    unittest.main()
