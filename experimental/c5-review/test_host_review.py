#!/usr/bin/env python3
"""Candidate 5 review, items B, C, D (and D5 adapter): reproduction tests.

Real native_host.py processes on a temporary state directory, the test plays
the extension over stdin/stdout (helpers from tests/test_host_replay.py).

    HOST_SOURCE=<native_host.py>   host under test (default: the repository's, = Candidate 5)
    ADAPTER_SOURCE=<adapter.py>    adapter under test for D5 (default: the repository's)

Every test asserts the SAFE behaviour. On Candidate 5 the tests named in
experimental/RC15-CANDIDATE-5-REVIEW.md fail (that is the reproduction); with
the proposal (run_review.py --proposed) they pass. Synthetic data only.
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
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "tests"))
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

    def test_B1_two_live_hosts_never_both_dispatch_a_send(self):
        h1, h2 = self.start(), self.start()
        time.sleep(1.0)
        self.append(self.cmd("send", "s-b1"))
        got = [m.get("nonce") for m in h1.drain(3.0)] + [m.get("nonce") for m in h2.drain(0.5)]
        self.assertEqual(got.count("s-b1"), 1, "the same send was dispatched by %d hosts" % got.count("s-b1"))

    def test_B2_two_live_hosts_offset_and_journal_stay_consistent(self):
        h1, h2 = self.start(), self.start()
        time.sleep(1.0)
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


class C_DispatchHistory(_Base):
    """Damaged dispatch history: a send that may have left must never be dispatched again,
    and must never be reported as definitely not sent."""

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

    def _reconcile(self, nonce):
        spec = importlib.util.spec_from_file_location("adapter_under_test", os.path.join(self.tmp, "transport", "adapter.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        ad = mod.Adapter(self.tmp)
        mod.file_log.send_intent(ad.log_path, "P-R", "m-" + nonce, nonce, "0" * 64, 10)
        mod.file_log.mark_uncertain(ad.log_path, "m-" + nonce, reason="timeout (test)")
        return ad.reconcile_send("m-" + nonce)["status"]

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
            mod.file_log.send_intent(ad.log_path, "P-5", "m-" + n, n, "0" * 64, 10)
            mod.file_log.send_confirm(ad.log_path, "m-" + n, "sent")
        ad.native_host_connected = lambda: True
        ad._write_command = lambda cmd: None
        stale = {"direction": "extension_to_coordinator",
                 "envelope": {"type": "read_result", "found": True, "content": "SYNTH-OLD-REPLY",
                              "reply_to_nonce": "s-old", "origin": "https://chatgpt.com"}}
        ad._wait_outbox = lambda nonce, timeout: stale
        res = ad.read_latest("chatgpt", "P-5")
        self.assertFalse(res.get("ok") and res.get("found"), "a reply to a superseded send advanced the discussion")


if __name__ == "__main__":
    unittest.main()
