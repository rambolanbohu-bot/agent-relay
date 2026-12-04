#!/usr/bin/env python3
"""RC15 candidate 5 (P0-C): Native Host transaction replay tests C01-C15.

Each test runs REAL native host processes (python native_host.py) on a
temporary state directory and plays the extension over stdin/stdout:
  - results of an earlier host process are never accepted (restart);
  - each result is consumed only as often as the protocol allows
    (send: one send_result + one reply_complete; others: one result);
  - a crash while a command is being forwarded never re-dispatches it
    (the inbox offset is durable BEFORE the command leaves the host);
  - stale, duplicate, incomplete or unprovable commands are refused;
  - every rejection record is content-free.

HOST_SOURCE=<path to a native_host.py> runs the same tests against another
host (tests/test_authorization_controls.py uses it for the Candidate 4
positive control: the old host must FAIL these tests).
"""

import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import queue

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
HOST_SOURCE = os.environ.get("HOST_SOURCE") or os.path.join(PKG, "transport", "native_host.py")
LOCKING = os.path.join(PKG, "orchestrator", "locking.py")
MARKER = "SYNTH-PRIVATE-REPLAY-TEXT-0005"


class _Reader(threading.Thread):
    """Reads native messages from the host's stdout. If a message header
    announces more than `stop_over` bytes, it reports the header and stops
    reading, so the host stays blocked inside that write (crash window)."""

    def __init__(self, stream, stop_over=None):
        super().__init__(daemon=True)
        self.stream = stream
        self.stop_over = stop_over
        self.q = queue.Queue()

    def _read(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.stream.read(n - len(buf))
            if not chunk:
                return None
            buf += chunk
        return buf

    def run(self):
        try:
            while True:
                header = self._read(4)
                if header is None:
                    self.q.put(("eof", None))
                    return
                (length,) = struct.unpack("<I", header)
                if self.stop_over is not None and length > self.stop_over:
                    self.q.put(("header", length))
                    return
                body = self._read(length)
                if body is None:
                    self.q.put(("eof", None))
                    return
                self.q.put(("msg", json.loads(body.decode("utf-8"))))
        except (OSError, ValueError):
            self.q.put(("eof", None))

    def next(self, timeout):
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return (None, None)


class Host:
    def __init__(self, root, state_dir, stop_over=None):
        self.proc = subprocess.Popen(
            [sys.executable, os.path.join(root, "transport", "native_host.py"),
             "--state-dir", state_dir],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.reader = _Reader(self.proc.stdout, stop_over)
        self.reader.start()

    def send(self, obj):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.proc.stdin.write(struct.pack("<I", len(raw)) + raw)
        self.proc.stdin.flush()

    def send_many(self, objs):
        data = b""
        for obj in objs:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            data += struct.pack("<I", len(raw)) + raw
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def forwarded(self, timeout=3.0):
        kind, value = self.reader.next(timeout)
        return value if kind == "msg" else None

    def drain(self, seconds):
        """All messages forwarded within `seconds`."""
        out, deadline = [], time.time() + seconds
        while time.time() < deadline:
            kind, value = self.reader.next(max(0.05, deadline - time.time()))
            if kind == "msg":
                out.append(value)
            elif kind in ("eof", "header"):
                break
        return out

    def kill(self):
        self.proc.kill()
        self.proc.wait(timeout=10)
        self._close()

    def stop(self):
        try:
            self.proc.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=10)
        self._close()

    def _close(self):
        for s in (self.proc.stdin, self.proc.stdout):
            try:
                s.close()
            except (OSError, ValueError):
                pass


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="c5-replay-")
        os.makedirs(os.path.join(self.tmp, "transport"))
        os.makedirs(os.path.join(self.tmp, "orchestrator"))
        shutil.copyfile(HOST_SOURCE, os.path.join(self.tmp, "transport", "native_host.py"))
        shutil.copyfile(LOCKING, os.path.join(self.tmp, "orchestrator", "locking.py"))
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.state)
        self.inbox = os.path.join(self.state, "inbox.jsonl")
        self.outbox = os.path.join(self.state, "outbox.jsonl")
        self.hosts = []

    def tearDown(self):
        for h in self.hosts:
            if h.proc.poll() is None:
                h.kill()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -- helpers -------------------------------------------------------------

    def start(self, stop_over=None):
        h = Host(self.tmp, self.state, stop_over)
        self.hosts.append(h)
        deadline = time.time() + 10
        while time.time() < deadline and not os.path.exists(os.path.join(self.state, "secret")):
            time.sleep(0.05)
        with open(os.path.join(self.state, "secret"), encoding="ascii") as f:
            self.secret = f.read().strip()
        return h

    def cmd(self, ctype, nonce, **extra):
        c = {"id": "cmd-" + nonce, "type": ctype, "site": "chatgpt", "nonce": nonce,
             "issued_at": time.time(), "auth": self.secret}
        if ctype == "send":
            c["text"] = "relay message " + nonce
        c.update(extra)
        for k in [k for k, v in c.items() if v is None]:
            del c[k]
        return c

    def append(self, *cmds, raw=None):
        with open(self.inbox, "ab") as f:
            for c in cmds:
                f.write((json.dumps(c, ensure_ascii=False) + "\n").encode("utf-8"))
            if raw is not None:
                f.write(raw)
            f.flush()

    def records(self):
        try:
            with open(self.outbox, encoding="utf-8") as f:
                return [json.loads(l) for l in f if l.strip()]
        except FileNotFoundError:
            return []

    def accepted(self, mtype, nonce):
        return [r for r in self.records() if r.get("direction") == "extension_to_coordinator"
                and (r.get("envelope") or {}).get("type") == mtype
                and (r.get("envelope") or {}).get("nonce") == nonce]

    def drops(self):
        return [r for r in self.records() if r.get("error") == "unsolicited_envelope_dropped"]

    def host_errors(self, error):
        return [r for r in self.records() if r.get("direction") == "host_error"
                and r.get("error") == error]

    def settle(self, predicate=None, timeout=5.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate is None or predicate():
                if predicate is None:
                    time.sleep(timeout)
                return True
            time.sleep(0.05)
        return False

    def sync(self, h, tag="sync"):
        """Round-trip a ping so every envelope written before it is processed."""
        n = "ping-%s-%d" % (tag, int(time.time() * 1e6))
        self.append(self.cmd("ping", n))
        got = h.forwarded(5)
        self.assertIsNotNone(got, "host did not forward the sync ping")
        h.send({"type": "pong", "nonce": n})
        self.assertTrue(self.settle(lambda: self.accepted("pong", n)), "sync pong not recorded")

    def dispatch(self, h, ctype, nonce, **extra):
        self.append(self.cmd(ctype, nonce, **extra))
        got = h.forwarded(5)
        self.assertIsNotNone(got, "%s %s was not forwarded" % (ctype, nonce))
        self.assertEqual(got.get("nonce"), nonce)
        return got

    def read_result(self, nonce, **extra):
        env = {"type": "read_result", "nonce": nonce, "found": True, "content": MARKER,
               "reply_to_nonce": "s-x", "origin": "https://chatgpt.com"}
        env.update(extra)
        return env

    def outbox_text(self):
        try:
            with open(self.outbox, encoding="utf-8") as f:
                return f.read()
        except FileNotFoundError:
            return ""

    # -- C01-C15 ---------------------------------------------------------------

    def test_C01_result_after_host_restart_is_refused(self):
        """Dispatched by process 1, never consumed; process 2 must not accept it."""
        h1 = self.start()
        self.dispatch(h1, "read_latest", "r-c01")
        self.sync(h1)   # the dispatch is fully recorded before the restart
        h1.kill()
        h2 = self.start()
        h2.send(self.read_result("r-c01"))
        self.sync(h2)
        self.assertEqual(self.accepted("read_result", "r-c01"), [])
        self.assertNotIn(MARKER, self.outbox_text())

    def test_C02_consumed_result_replayed_after_restart_is_refused(self):
        h1 = self.start()
        self.dispatch(h1, "send", "s-c02")
        h1.send({"type": "send_result", "nonce": "s-c02", "ok": True, "delivery": "message_sent",
                 "message_id": "m1"})
        self.assertTrue(self.settle(lambda: self.accepted("send_result", "s-c02")))
        h1.kill()
        h2 = self.start()
        h2.send({"type": "send_result", "nonce": "s-c02", "ok": True, "delivery": "message_sent",
                 "message_id": "m1"})
        h2.send({"type": "reply_complete", "nonce": "s-c02", "content_sha256": "0" * 64})
        self.sync(h2)
        self.assertEqual(len(self.accepted("send_result", "s-c02")), 1)
        self.assertEqual(self.accepted("reply_complete", "s-c02"), [])

    def test_C03_same_read_result_is_consumed_once(self):
        h = self.start()
        self.dispatch(h, "read_latest", "r-c03")
        h.send(self.read_result("r-c03"))
        h.send(self.read_result("r-c03"))
        self.sync(h)
        self.assertEqual(len(self.accepted("read_result", "r-c03")), 1)
        self.assertIn("already_consumed", {d.get("reason") for d in self.drops()})

    def test_C04_send_result_and_reply_complete_each_once(self):
        h = self.start()
        self.dispatch(h, "send", "s-c04")
        h.send({"type": "reply_complete", "nonce": "s-c04", "content_sha256": "a" * 64})
        h.send({"type": "send_result", "nonce": "s-c04", "ok": True, "delivery": "message_sent"})
        h.send({"type": "send_result", "nonce": "s-c04", "ok": True, "delivery": "message_sent"})
        h.send({"type": "reply_complete", "nonce": "s-c04", "content_sha256": "a" * 64})
        self.sync(h)
        self.assertEqual(len(self.accepted("send_result", "s-c04")), 1)
        self.assertEqual(len(self.accepted("reply_complete", "s-c04")), 1)

    def test_C05_result_type_must_match_the_command(self):
        h = self.start()
        self.dispatch(h, "read_latest", "r-c05")
        h.send({"type": "reply_complete", "nonce": "r-c05", "content_sha256": "b" * 64})
        h.send({"type": "send_result", "nonce": "r-c05", "ok": True})
        self.sync(h)
        self.assertEqual(self.accepted("reply_complete", "r-c05"), [])
        self.assertEqual(self.accepted("send_result", "r-c05"), [])
        # The read itself can still be answered once.
        h.send(self.read_result("r-c05"))
        self.sync(h, "2")
        self.assertEqual(len(self.accepted("read_result", "r-c05")), 1)

    def test_C06_result_of_another_session_is_refused(self):
        h = self.start()
        self.dispatch(h, "read_latest", "r-c06", session_id="P-1")
        h.send(self.read_result("r-c06", session_id="P-2"))
        self.sync(h)
        self.assertEqual(self.accepted("read_result", "r-c06"), [])
        self.assertIn("session_mismatch", {d.get("reason") for d in self.drops()})

    def test_C07_revoke_cancels_pending_page_data(self):
        h = self.start()
        self.dispatch(h, "read_latest", "r-c07")
        self.dispatch(h, "send", "s-c07")
        h.send({"type": "authorization_event", "site": "chatgpt", "event": "revoked",
                "reason": "revoked_by_user"})
        h.send(self.read_result("r-c07"))
        h.send({"type": "reply_complete", "nonce": "s-c07", "content_sha256": "c" * 64})
        h.send({"type": "send_result", "nonce": "s-c07", "ok": True, "delivery": "message_sent"})
        self.sync(h)
        self.assertEqual(self.accepted("read_result", "r-c07"), [])
        self.assertEqual(self.accepted("reply_complete", "s-c07"), [])
        # The click evidence of the send is still recorded (never lost).
        self.assertEqual(len(self.accepted("send_result", "s-c07")), 1)
        self.assertNotIn(MARKER, self.outbox_text())
        # A content-free refusal for the cancelled read still reaches run.py.
        self.dispatch(h, "read_latest", "r-c07b")
        h.send({"type": "authorization_event", "site": "chatgpt", "event": "revoked",
                "reason": "revoked_by_user"})
        h.send({"type": "read_result", "nonce": "r-c07b", "ok": False, "found": False,
                "error": "authorization_revoked"})
        self.sync(h, "2")
        self.assertEqual(len(self.accepted("read_result", "r-c07b")), 1)

    def test_C08_concurrent_duplicate_envelopes(self):
        h = self.start()
        self.dispatch(h, "send", "s-c08")
        h.send_many([{"type": "send_result", "nonce": "s-c08", "ok": True,
                      "delivery": "message_sent"}] * 20)
        self.sync(h)
        self.assertEqual(len(self.accepted("send_result", "s-c08")), 1)

    def test_C09_crash_while_forwarding_never_redispatches(self):
        """The offset crash-replay risk: kill the host while it is blocked
        writing a send to the extension (after an earlier send in the same
        batch was fully forwarded), restart it, and check nothing is
        dispatched again."""
        h1 = self.start(stop_over=100000)
        self.sync(h1, "c09")   # normal running state: the offset file exists before the batch
        big = "B" * 300000
        self.append(self.cmd("send", "s-c09a"), self.cmd("send", "s-c09b", text=big))
        first = h1.forwarded(5)
        self.assertIsNotNone(first)
        self.assertEqual(first.get("nonce"), "s-c09a")
        kind, length = h1.reader.next(5)
        self.assertEqual(kind, "header", "host did not start forwarding the second send")
        h1.kill()   # crash inside the write of s-c09b
        h2 = self.start()
        again = h2.drain(3.0)
        nonces = [m.get("nonce") for m in again]
        self.assertNotIn("s-c09a", nonces, "a send that was already forwarded was re-dispatched")
        self.assertNotIn("s-c09b", nonces, "a send interrupted mid-forward was re-dispatched")

    def test_C10_unreadable_dispatch_state_refuses_backlog_sends(self):
        h0 = self.start()
        h0.stop()
        self.append(self.cmd("send", "s-c10"))
        with open(os.path.join(self.state, "inbox.offset"), "w", encoding="ascii") as f:
            f.write("garbage")
        h = self.start()
        got = h.drain(2.0)
        self.assertNotIn("s-c10", [m.get("nonce") for m in got])
        errs = self.host_errors("dispatch_state_unknown")
        self.assertEqual([e.get("nonce") for e in errs], ["s-c10"])
        # New commands after the backlog work normally.
        self.dispatch(h, "send", "s-c10-new")
        h.stop()
        # An unreadable dispatch journal: sends are refused, never guessed.
        os.remove(os.path.join(self.state, "dispatch.jsonl"))
        os.makedirs(os.path.join(self.state, "dispatch.jsonl"))
        h2 = self.start()
        self.append(self.cmd("send", "s-c10-j"))
        self.assertTrue(self.settle(lambda: [e for e in self.host_errors("dispatch_state_unknown")
                                             if e.get("nonce") == "s-c10-j"]))
        self.assertNotIn("s-c10-j", [m.get("nonce") for m in h2.drain(1.0)])

    def test_C11_expired_command_is_never_dispatched(self):
        h = self.start()
        self.append(self.cmd("send", "s-c11", issued_at=time.time() - 120),
                    self.cmd("read_latest", "r-c11", issued_at=time.time() - 120))
        self.assertTrue(self.settle(lambda: len(self.host_errors("command_expired")) == 2))
        self.assertEqual(h.drain(1.0), [])

    def test_C12_send_without_issued_at_is_refused(self):
        h = self.start()
        c = self.cmd("send", "s-c12")
        del c["issued_at"]
        self.append(c)
        self.assertTrue(self.settle(lambda: self.host_errors("missing_issued_at")))
        self.assertEqual(h.drain(1.0), [])

    def test_C13_duplicate_send_nonce_across_restart(self):
        h1 = self.start()
        self.dispatch(h1, "send", "s-c13")
        h1.kill()
        h2 = self.start()
        self.append(self.cmd("send", "s-c13"))
        self.assertTrue(self.settle(lambda: self.host_errors("duplicate_send_nonce")))
        self.assertNotIn("s-c13", [m.get("nonce") for m in h2.drain(1.0)])
        # Same process duplicate, too.
        self.dispatch(h2, "send", "s-c13b")
        self.append(self.cmd("send", "s-c13b"))
        self.assertTrue(self.settle(lambda: len(self.host_errors("duplicate_send_nonce")) == 2))
        self.assertEqual(h2.drain(1.0), [])
        for e in self.host_errors("duplicate_send_nonce"):
            self.assertNotIn("nonce", e)

    def test_C14_incomplete_inbox_record_is_not_processed_early(self):
        h = self.start()
        line = json.dumps(self.cmd("send", "s-c14")).encode("utf-8")
        self.append(raw=line[:25])
        self.assertEqual(h.drain(1.5), [])
        self.append(raw=line[25:] + b"\n")
        got = h.forwarded(5)
        self.assertIsNotNone(got)
        self.assertEqual(got.get("nonce"), "s-c14")
        self.assertEqual(h.drain(1.0), [])
        self.assertEqual(self.host_errors("bad_inbox_json"), [])

    def test_C15_rejection_records_are_content_free(self):
        h = self.start()
        self.dispatch(h, "read_latest", "r-c15")
        h.send(self.read_result("r-c15"))
        h.send(self.read_result("r-c15"))                  # duplicate
        h.send(self.read_result("never-dispatched"))       # unsolicited
        h.send({"type": "page_dump", "content": MARKER})   # unexpected type
        self.append(raw=("{not json " + MARKER + "\n").encode("utf-8"))
        self.sync(h)
        self.assertTrue(self.settle(lambda: self.host_errors("bad_inbox_json")))
        text = self.outbox_text()
        self.assertEqual(text.count(MARKER), 1, "only the one accepted read result may carry content")
        for d in self.drops():
            self.assertEqual(set(d) - {"direction", "error", "reason", "envelope_type", "ts"}, set())
        for e in self.host_errors("bad_inbox_json"):
            self.assertNotIn("line", e)


if __name__ == "__main__":
    unittest.main()
