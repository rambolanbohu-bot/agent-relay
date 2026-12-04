#!/usr/bin/env python3
"""RC15 candidate 6: Native Host process exclusivity (B), dispatch-history integrity (C),
session/transaction binding of page data (D) and the host side of pause (E5).

Promoted from the candidate-5 review (experimental/c5-review) and extended with the
candidate-6 checks: abnormal exit of the lock holder, lock wait timeout, lock file
never removed; repeated restarts after corruption, journal recreated and restarted,
rollback plus corruption, valid JSON with missing fields, a historical nonce on a new
line, a crash while the quarantine is written; normal ChatGPT <-> Muse alternation,
cross-site and consumed replies, origin mismatch.

Real native_host.py processes on a temporary state directory, the test plays
the extension over stdin/stdout (helpers from tests/test_host_replay.py).

    HOST_SOURCE=<native_host.py>   host under test (default: the repository's, = Candidate 5)
    ADAPTER_SOURCE=<adapter.py>    adapter under test for D5 (default: the repository's)

Every test asserts the SAFE behaviour; Candidate 5's host and adapter fail the
reproduced ones (tests/test_authorization_controls.py positive control). Synthetic data only.
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from test_host_replay import Host, MARKER  # noqa: E402

HOST_SOURCE = os.environ.get("HOST_SOURCE") or os.path.join(REPO, "transport", "native_host.py")
ADAPTER_SOURCE = os.environ.get("ADAPTER_SOURCE") or os.path.join(REPO, "transport", "adapter.py")


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="c5-review-")
        os.makedirs(os.path.join(self.tmp, "transport"))
        os.makedirs(os.path.join(self.tmp, "orchestrator"))
        shutil.copyfile(HOST_SOURCE, os.path.join(self.tmp, "transport", "native_host.py"))
        for name in ("locking.py", "file_log.py"):
            shutil.copyfile(os.path.join(REPO, "orchestrator", name), os.path.join(self.tmp, "orchestrator", name))
        shutil.copyfile(ADAPTER_SOURCE, os.path.join(self.tmp, "transport", "adapter.py"))
        # adapter layout: <skill>/orchestrator/state/native_host
        self.state = os.path.join(self.tmp, "orchestrator", "state", "native_host")
        os.makedirs(self.state)
        self.inbox = os.path.join(self.state, "inbox.jsonl")
        self.outbox = os.path.join(self.state, "outbox.jsonl")
        self.journal = os.path.join(self.state, "dispatch.jsonl")
        self.offset = os.path.join(self.state, "inbox.offset")
        self.hosts = []

    def tearDown(self):
        for h in self.hosts:
            if h.proc.poll() is None:
                h.kill()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def start(self, wait_secret=True):
        h = Host(self.tmp, self.state)
        self.hosts.append(h)
        deadline = time.time() + 10
        while wait_secret and time.time() < deadline and not os.path.exists(os.path.join(self.state, "secret")):
            time.sleep(0.05)
        with open(os.path.join(self.state, "secret"), encoding="ascii") as f:
            self.secret = f.read().strip()
        return h

    def cmd(self, ctype, nonce, **extra):
        c = {"id": "cmd-" + nonce, "type": ctype, "site": "chatgpt", "nonce": nonce,
             "issued_at": time.time(), "auth": self.secret}
        if ctype == "send":
            c["text"] = "RC15-REVIEW " + nonce
        c.update(extra)
        return c

    def append(self, *cmds):
        with open(self.inbox, "ab") as f:
            for c in cmds:
                f.write((json.dumps(c) + "\n").encode("utf-8"))

    def records(self):
        try:
            with open(self.outbox, encoding="utf-8") as f:
                return [json.loads(l) for l in f if l.strip()]
        except FileNotFoundError:
            return []

    def errors(self, error):
        return [r for r in self.records() if r.get("direction") == "host_error" and r.get("error") == error]

    def accepted(self, mtype, nonce):
        return [r for r in self.records() if r.get("direction") == "extension_to_coordinator"
                and (r.get("envelope") or {}).get("type") == mtype and (r.get("envelope") or {}).get("nonce") == nonce]

    def wait(self, pred, timeout=5.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if pred():
                return True
            time.sleep(0.05)
        return False

    def dispatch(self, h, ctype, nonce, **extra):
        self.append(self.cmd(ctype, nonce, **extra))
        got = h.forwarded(5)
        self.assertIsNotNone(got, "not forwarded: " + nonce)
        self.assertEqual(got.get("nonce"), nonce)

    def sync(self, h, tag):
        n = "ping-" + tag
        self.append(self.cmd("ping", n))
        self.assertIsNotNone(h.forwarded(5))
        h.send({"type": "pong", "nonce": n})
        self.assertTrue(self.wait(lambda: self.accepted("pong", n)))


class B_MultipleHosts(_Base):
    """Two real host processes on the same state directory."""

    def _both_settled(self, hosts, tag):
        """Readiness by state, not by a sleep: a ping is appended, and each host has
        settled once it forwarded that ping (it loaded its state and is dispatching)
        or exited (refused by the lock). Without the lock both hosts forward the ping,
        so the send that follows meets two dispatching hosts every time (this is what
        makes mutation M17 detectable regardless of how fast a host starts)."""
        n = "ping-ready-" + tag
        self.append(self.cmd("ping", n))
        deadline = time.time() + 30
        for h in hosts:
            while time.time() < deadline:
                if h.proc.poll() is not None:
                    break
                m = h.forwarded(0.2)
                if m is not None and m.get("nonce") == n:
                    break
            else:
                self.fail("host neither dispatched the readiness ping nor exited within 30 s")

    def test_B1_two_live_hosts_never_both_dispatch_a_send(self):
        h1, h2 = self.start(), self.start()
        self._both_settled((h1, h2), "b1")
        self.append(self.cmd("send", "s-b1"))
        got = [m.get("nonce") for m in h1.drain(3.0)] + [m.get("nonce") for m in h2.drain(0.5)]
        self.assertEqual(got.count("s-b1"), 1, "the same send was dispatched by %d hosts" % got.count("s-b1"))

    def test_B2_two_live_hosts_offset_and_journal_stay_consistent(self):
        h1, h2 = self.start(), self.start()
        self._both_settled((h1, h2), "b2")
        for i in range(8):
            self.append(self.cmd("send", "s-b2-%d" % i))
            time.sleep(0.15)
        got = [m.get("nonce") for m in h1.drain(3.0)] + [m.get("nonce") for m in h2.drain(0.5)]
        self.assertEqual(sorted(got), sorted("s-b2-%d" % i for i in range(8)), "dispatches: %r" % got)
        with open(self.journal, encoding="utf-8") as f:
            nonces = [json.loads(l).get("nonce") for l in f if l.strip()]
        nonces = [n for n in nonces if n]
        self.assertEqual(len(nonces), len(set(nonces)), "duplicate dispatch intents in the journal")

    def test_B3_new_host_starting_while_the_old_one_exits(self):
        h1 = self.start()
        self.sync(h1, "b3")                 # the offset file exists (normal running state)
        h1.proc.stdin.close()               # the old host begins to exit (port closed)
        h2 = self.start()                   # Chrome starts the next one at once
        time.sleep(0.4)                     # both processes exist; the old one is exiting
        self.append(self.cmd("send", "s-b3"))
        got = [m.get("nonce") for m in h2.drain(4.0)]
        try:
            got += [m.get("nonce") for m in h1.drain(0.5)]
        except Exception:
            pass
        self.assertEqual(got.count("s-b3"), 1, "dispatches: %r" % got)


class _History(_Base):

    def _dispatched(self, nonces, issued_at=None):
        h = self.start()
        for n in nonces:
            extra = {"issued_at": issued_at} if issued_at else {}
            self.dispatch(h, "send", n, **extra)
            h.send({"type": "send_result", "nonce": n, "ok": True, "delivery": "message_sent",
                    "message_id": "dom-" + n})
            self.assertTrue(self.wait(lambda: self.accepted("send_result", n)))
        h.stop()

    def _journal_lines(self):
        with open(self.journal, encoding="utf-8") as f:
            return f.read().split("\n")

    def _restart_and_collect(self, seconds=2.0):
        h = self.start()
        return [m.get("nonce") for m in h.drain(seconds)]

    def _reconcile(self, nonce):
        spec = importlib.util.spec_from_file_location("adapter_under_test", os.path.join(self.tmp, "transport", "adapter.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        ad = mod.Adapter(self.tmp)
        mod.file_log.send_intent(ad.log_path, "P-R", "m-" + nonce, nonce, "0" * 64, 10)
        mod.file_log.mark_uncertain(ad.log_path, "m-" + nonce, reason="timeout (test)")
        return ad.reconcile_send("m-" + nonce)["status"]

class C_DispatchHistory(_History):
    """Damaged dispatch history: a send that may have left must never be dispatched again,
    and must never be reported as definitely not sent."""

    def test_C1_corrupt_middle_record_plus_offset_rollback(self):
        self._dispatched(["s-c1a", "s-c1b", "s-c1c"])
        lines = self._journal_lines()
        idx = next(i for i, l in enumerate(lines) if "s-c1b" in l)
        lines[idx] = lines[idx][:20] + "#corrupt#"
        with open(self.journal, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        with open(self.offset, "w", encoding="ascii") as f:
            f.write("0")                       # offset rolled back (a valid, but stale, value)
        got = self._restart_and_collect()
        self.assertEqual(got, [], "re-dispatched after rollback: %r" % got)

    def test_C2_truncated_tail_does_not_swallow_the_next_record(self):
        self._dispatched(["s-c2a"])
        with open(self.journal, "a", encoding="utf-8") as f:
            f.write('{"ts": "x", "event": "dispatch_in')        # crash inside a journal write
        h = self.start()
        self.sync(h, "c2")      # the restarted host is running (sends written while it starts stay UNCERTAIN)
        self.dispatch(h, "send", "s-c2b")
        h.stop()
        ok = []
        with open(self.journal, encoding="utf-8") as f:
            for line in f:
                try:
                    ok.append(json.loads(line).get("nonce"))
                except ValueError:
                    pass
        self.assertIn("s-c2b", ok, "the record after a truncated tail is unreadable")

    def test_C3_journal_lost_plus_offset_rollback(self):
        self._dispatched(["s-c3a", "s-c3b"])
        os.remove(self.journal)
        with open(self.offset, "w", encoding="ascii") as f:
            f.write("0")
        got = self._restart_and_collect()
        self.assertEqual(got, [], "re-dispatched after journal loss: %r" % got)

    def test_C4_offset_corrupt_backlog_is_refused(self):
        self._dispatched(["s-c4"])
        with open(self.offset, "w", encoding="ascii") as f:
            f.write("garbage")
        got = self._restart_and_collect()
        self.assertEqual(got, [])

    def test_C5_offset_rollback_after_expiry_never_reports_a_delivered_send_as_not_sent(self):
        # Dispatched (and delivered) 28 s after it was issued, then the offset rolls back.
        self._dispatched(["s-c5"], issued_at=time.time() - 28)
        time.sleep(3)
        with open(self.offset, "w", encoding="ascii") as f:
            f.write("0")
        self.assertEqual(self._restart_and_collect(), [])
        self.assertEqual(self._reconcile("s-c5"), "sent",
                         "reconcile used a later 'command_expired' record for a delivered send")

    def test_C6_historical_nonce_reappended_never_reports_a_delivered_send_as_not_sent(self):
        self._dispatched(["s-c6"])
        h = self.start()
        self.append(self.cmd("send", "s-c6", issued_at=time.time() - 120))   # old line written again
        time.sleep(1.5)
        self.assertEqual([m.get("nonce") for m in h.drain(0.5)], [])
        self.assertEqual(self._reconcile("s-c6"), "sent")


class D_SessionIdentity(_Base):
    def test_D1_page_data_without_session_id_is_refused(self):
        h = self.start()
        self.dispatch(h, "read_latest", "r-d1", session_id="P-1")
        h.send({"type": "read_result", "nonce": "r-d1", "found": True, "content": MARKER, "reply_to_nonce": "s-x"})
        self.sync(h, "d1")
        self.assertEqual(self.accepted("read_result", "r-d1"), [])

    def test_D2_page_data_with_wrong_session_is_refused(self):
        h = self.start()
        self.dispatch(h, "read_latest", "r-d2", session_id="P-1")
        h.send({"type": "read_result", "nonce": "r-d2", "found": True, "content": MARKER, "session_id": "P-2"})
        self.sync(h, "d2")
        self.assertEqual(self.accepted("read_result", "r-d2"), [])

    def test_D3_reply_complete_without_session_id_is_refused(self):
        h = self.start()
        self.dispatch(h, "send", "s-d3", session_id="P-1")
        h.send({"type": "reply_complete", "nonce": "s-d3", "content_sha256": "a" * 64})
        self.sync(h, "d3")
        self.assertEqual(self.accepted("reply_complete", "s-d3"), [])

    def test_D4_content_free_error_without_session_id_is_still_accepted(self):
        h = self.start()
        self.dispatch(h, "read_latest", "r-d4", session_id="P-1")
        h.send({"type": "read_result", "nonce": "r-d4", "ok": False, "found": False, "error": "not_authorized"})
        self.sync(h, "d4")
        self.assertEqual(len(self.accepted("read_result", "r-d4")), 1)

    def test_E5_pause_event_blocks_page_data_already_in_flight(self):
        # Host layer of item E: the extension's "paused" event cancels pending page data.
        h = self.start()
        self.dispatch(h, "read_latest", "r-e5", session_id="P-1")
        h.send({"type": "authorization_event", "event": "paused", "reason": "user"})
        h.send({"type": "read_result", "nonce": "r-e5", "found": True, "content": MARKER, "session_id": "P-1"})
        self.sync(h, "e5")
        self.assertEqual(self.accepted("read_result", "r-e5"), [])

    def test_D5_adapter_accepts_only_the_reply_to_the_latest_relay_send(self):
        spec = importlib.util.spec_from_file_location("adapter_d5", os.path.join(self.tmp, "transport", "adapter.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        ad = mod.Adapter(self.tmp)
        for n in ("s-old", "s-new"):
            mod.file_log.send_intent(ad.log_path, "P-5", "m-" + n, n, "0" * 64, 10, extra={"site": "chatgpt"})
            mod.file_log.send_confirm(ad.log_path, "m-" + n, "sent")
        ad.native_host_connected = lambda: True
        ad._write_command = lambda cmd: None
        stale = {"direction": "extension_to_coordinator",
                 "envelope": {"type": "read_result", "found": True, "content": "SYNTH-OLD-REPLY",
                              "reply_to_nonce": "s-old", "origin": "https://chatgpt.com"}}
        ad._wait_outbox = lambda nonce, timeout: stale
        res = ad.read_latest("chatgpt", "P-5")
        self.assertFalse(res.get("ok") and res.get("found"), "a reply to a superseded send advanced the discussion")


class B2_LockLifecycle(_Base):
    def _forwarded(self, h, seconds):
        return [m.get("nonce") for m in h.drain(seconds)]

    def test_B4_holder_killed_new_host_takes_over(self):
        h1 = self.start()
        self.sync(h1, "b4")
        h1.kill()                                   # abnormal exit: the OS releases the lock
        h2 = self.start()
        self.append(self.cmd("send", "s-b4"))
        self.assertEqual(self._forwarded(h2, 4.0), ["s-b4"])

    def test_B5_lock_wait_timeout_exits_without_dispatching(self):
        h1 = self.start()
        self.sync(h1, "b5")
        h2 = self.start()
        t0 = time.time()
        self.assertEqual(h2.proc.wait(timeout=30), 3)          # gave up after the wait
        self.assertGreaterEqual(time.time() - t0, 5)
        self.assertTrue(self.errors("host_busy"))
        self.append(self.cmd("send", "s-b5"))
        self.assertEqual(self._forwarded(h1, 2.0), ["s-b5"])     # the holder keeps working alone

    def test_B6_lock_file_is_never_removed_or_replaced(self):
        h1 = self.start()
        self.sync(h1, "b6")
        lock = os.path.join(self.state, "host.lock")
        before = os.stat(lock)
        h2 = self.start()
        time.sleep(2)
        after = os.stat(lock)
        self.assertEqual((before.st_ino, before.st_dev), (after.st_ino, after.st_dev))
        h2.kill()
        h1.stop()
        self.assertTrue(os.path.exists(lock))


class C2_PersistentQuarantine(_History):
    def _rollback(self):
        with open(self.offset, "w", encoding="ascii") as f:
            f.write("0")

    def _corrupt(self, nonce):
        lines = self._journal_lines()
        idx = next(i for i, l in enumerate(lines) if nonce in l)
        lines[idx] = lines[idx][:20] + "#corrupt#"
        with open(self.journal, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

    def test_C7_quarantine_survives_repeated_restarts(self):
        self._dispatched(["s-c7a", "s-c7b"])
        self._corrupt("s-c7b")
        for attempt in range(3):
            self._rollback()
            got = self._restart_and_collect(1.5)
            self.assertEqual(got, [], "attempt %d re-dispatched %r" % (attempt, got))
            for h in self.hosts:
                if h.proc.poll() is None:
                    h.stop()
        with open(os.path.join(self.state, "dispatch.quarantine.json"), encoding="utf-8") as f:
            self.assertIn("journal_corrupt_record", json.load(f)["reasons"])

    def test_C8_new_journal_does_not_restore_trust(self):
        self._dispatched(["s-c8a", "s-c8b"])
        os.remove(self.journal)
        self.assertEqual(self._restart_and_collect(1.0), [])     # journal recreated here
        for h in self.hosts:
            h.stop()
        self.assertTrue(os.path.exists(self.journal))
        self._rollback()
        self.assertEqual(self._restart_and_collect(1.5), [])     # still untrusted afterwards

    def test_C9_rollback_and_corruption_together(self):
        self._dispatched(["s-c9a", "s-c9b", "s-c9c"])
        self._corrupt("s-c9a")
        self._corrupt("s-c9c")
        self._rollback()
        self.assertEqual(self._restart_and_collect(), [])
        self.assertEqual(sorted(e.get("nonce") for e in self.errors("dispatch_state_unknown")), ["s-c9a", "s-c9c"])

    def test_C10_valid_json_with_missing_fields_is_corruption(self):
        self._dispatched(["s-c10"])
        lines = self._journal_lines()
        idx = next(i for i, l in enumerate(lines) if "s-c10" in l)
        rec = json.loads(lines[idx])
        del rec["line"]
        lines[idx] = json.dumps(rec)
        with open(self.journal, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        lines.append(json.dumps({"event": "dispatch_intent", "type": "send"}))   # no nonce at all
        with open(self.journal, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        self._rollback()
        self.assertEqual(self._restart_and_collect(), [])
        self.assertTrue(self.errors("dispatch_state_suspect"))

    def test_C11_historical_nonce_on_a_new_line_with_a_fresh_time(self):
        self._dispatched(["s-c11"])
        h = self.start()
        self.append(self.cmd("send", "s-c11"))        # same nonce, new line, fresh issued_at
        time.sleep(1.5)
        self.assertEqual([m.get("nonce") for m in h.drain(0.5)], [])
        dup = self.errors("duplicate_send_nonce")
        self.assertTrue(dup)
        self.assertTrue(all("nonce" not in e for e in dup))
        self.assertEqual(self._reconcile("s-c11"), "sent")

    def test_C12_crash_while_writing_the_quarantine(self):
        self._dispatched(["s-c12a", "s-c12b"])
        self._corrupt("s-c12b")
        with open(os.path.join(self.state, "dispatch.quarantine.json.tmp"), "w") as f:
            f.write('{"untrusted_bef')                 # the previous attempt died mid-write
        self._rollback()
        self.assertEqual(self._restart_and_collect(), [])
        for h in self.hosts:
            h.stop()
        with open(os.path.join(self.state, "dispatch.quarantine.json"), "w") as f:
            f.write("{garbage")                        # an unreadable quarantine fails closed
        self._rollback()
        self.assertEqual(self._restart_and_collect(), [])


class D2_CurrentTransaction(_Base):
    """The adapter accepts only the reply to the current, confirmed send on that site, once."""

    def adapter(self):
        spec = importlib.util.spec_from_file_location("adapter_tx", os.path.join(self.tmp, "transport", "adapter.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        ad = mod.Adapter(self.tmp)
        ad.native_host_connected = lambda: True
        ad._write_command = lambda cmd: None
        return mod, ad

    def sent(self, mod, ad, nonce, site, project="P-6"):
        mod.file_log.send_intent(ad.log_path, project, "m-" + nonce, nonce, "0" * 64, 10, extra={"site": site})
        mod.file_log.send_confirm(ad.log_path, "m-" + nonce, "sent")

    def read(self, ad, site, reply_to, text, streaming=False, origin=None):
        rec = {"direction": "extension_to_coordinator",
               "envelope": {"type": "read_result", "found": True, "content": text, "reply_to_nonce": reply_to,
                            "streaming": streaming,
                            "origin": origin or {"chatgpt": "https://chatgpt.com", "muse": "https://muse.ai"}[site]}}
        ad._wait_outbox = lambda nonce, timeout: rec
        return ad.read_latest(site, "P-6")

    def test_D6_normal_chatgpt_muse_alternation_is_not_blocked(self):
        mod, ad = self.adapter()
        for i, site in enumerate(("chatgpt", "muse", "chatgpt", "muse")):
            self.sent(mod, ad, "s-d6-%d" % i, site)
            partial = self.read(ad, site, "s-d6-%d" % i, "SYNTH-PART-%d" % i, streaming=True)
            self.assertTrue(partial.get("found"), partial)            # a streaming read is not consumption
            final = self.read(ad, site, "s-d6-%d" % i, "SYNTH-REPLY-%d" % i)
            self.assertEqual((final.get("ok"), final.get("found"), final.get("content")),
                             (True, True, "SYNTH-REPLY-%d" % i), (site, final))

    def test_D7_reply_to_the_other_site_or_an_older_transaction_is_refused(self):
        mod, ad = self.adapter()
        self.sent(mod, ad, "s-d7-c1", "chatgpt")
        self.sent(mod, ad, "s-d7-m1", "muse")
        self.sent(mod, ad, "s-d7-c2", "chatgpt")
        for site, reply_to in (("chatgpt", "s-d7-m1"), ("chatgpt", "s-d7-c1"), ("muse", "s-d7-c2")):
            res = self.read(ad, site, reply_to, "SYNTH-STALE")
            self.assertFalse(res.get("found"), (site, reply_to, res))

    def test_D8_a_final_reply_is_consumed_once(self):
        mod, ad = self.adapter()
        self.sent(mod, ad, "s-d8", "chatgpt")
        self.assertTrue(self.read(ad, "chatgpt", "s-d8", "SYNTH-ONCE").get("found"))
        again = self.read(ad, "chatgpt", "s-d8", "SYNTH-ONCE-AGAIN")
        self.assertEqual((again.get("ok"), again.get("found"), again.get("reason")), (True, False, "reply_already_consumed"))

    def test_D9_origin_of_another_site_is_refused(self):
        mod, ad = self.adapter()
        self.sent(mod, ad, "s-d9", "chatgpt")
        res = self.read(ad, "chatgpt", "s-d9", "SYNTH-WRONG-ORIGIN", origin="https://muse.ai")
        self.assertEqual(res.get("error"), "reply_site_mismatch")


if __name__ == "__main__":
    unittest.main()
