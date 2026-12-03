"""RC15 candidate 2: `adapter.py health` is the W4b "real communication" step (the
extension only reports `native host connected` after the host has spoken). It must
never send, resend or change any message state. Real native_host.py; this test plays
the extension side, as in test_adapter_nonce.py."""
import os
import sys
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(PKG, "orchestrator"))

import file_log  # noqa: E402
import test_adapter_nonce  # noqa: E402  (module import: its tests are not re-collected here)
from test_native_host import read_msg, write_msg  # noqa: E402


class HealthIsReadOnly(unittest.TestCase):
    setUp = test_adapter_nonce.TestAdapterNonce.setUp
    tearDown = test_adapter_nonce.TestAdapterNonce.tearDown

    def _extension_loop(self):
        self.forwarded = getattr(self, "forwarded", [])
        while not self._stop.is_set():
            try:
                msg = read_msg(self.proc, timeout=2)
            except Exception:
                return
            if msg is None:
                # read_msg returns None for an idle timeout AND for EOF. An idle gap is only
                # scheduling delay (a busy runner can exceed 2 s between commands): keep serving.
                # Stop only when the host has exited (EOF) or the test is over.
                if self.proc.poll() is not None:
                    return
                continue
            if isinstance(msg, dict):
                self.forwarded.append(msg.get("type"))
                if msg.get("type") == "health":
                    write_msg(self.proc, {"type": "health_result", "origin": "https://chatgpt.com",
                                          "nonce": msg.get("nonce"), "ok": True, "composer_found": True,
                                          "send_button_found": False, "streaming": False})

    def test_health_sends_nothing_and_leaves_message_state_alone(self):
        self.forwarded = []
        log = self.adapter.log_path
        file_log.send_intent(log, "P-1", "m-open", "nonce-open-0001")
        file_log.mark_uncertain(log, "m-open", "receipt_lost")
        before = file_log.read_records(log)
        for _ in range(3):
            self.assertTrue(self.adapter.health("chatgpt", "P-1")["ok"])
        after = file_log.read_records(log)
        new = after[len(before):]
        self.assertEqual(after[:len(before)], before)  # nothing rewritten
        self.assertEqual({r["kind"] for r in new}, {"adapter_op"})
        self.assertEqual({r["op"] for r in new}, {"health"})
        self.assertEqual(self.forwarded, ["health"] * 3)  # no send, no resend
        self.assertEqual(file_log.pending_intents(log), [])
        self.assertEqual([r["message_id"] for r in file_log.list_uncertain(log)], ["m-open"])
        self.assertFalse(any(r["kind"] in ("send_intent", "send_success", "send_failed", "send_reconciled")
                             for r in new))

    def test_health_is_routed_as_a_read_only_command(self):
        with open(os.path.join(PKG, "transport", "extension", "background.js"), encoding="utf-8") as handle:
            background = handle.read()
        body = background.split("function isReadOnlyCommand(type) {")[1].split("}")[0]
        self.assertIn('"health"', body)
        with open(os.path.join(PKG, "transport", "extension", "content.js"), encoding="utf-8") as handle:
            content = handle.read()
        health = content.split("function doHealth(nonce) {")[1].split("\n  }\n")[0]
        for forbidden in ("click(", "dispatchEvent", "sendMessage", ".value =", "execCommand"):
            self.assertNotIn(forbidden, health)


if __name__ == "__main__":
    unittest.main()
