"""Legacy Windows console code pages must not crash the installer or approval page.

Found by the first Windows CI run: the approval page printed Chinese text
before serve_forever; on a cp1252 console that raised UnicodeEncodeError, the
server thread died and the test teardown hung. Installer and uninstaller print
Chinese too, and install.py shows the one-time PIN after such prints.
"""
import io
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import http.client

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(PKG, "approvals"))
sys.path.insert(0, os.path.join(PKG, "orchestrator"))

from local_approval_page import LocalApprovalPage, set_pin  # noqa: E402
from approvals import ApprovalStore  # noqa: E402

LEGACY = dict(os.environ, PYTHONIOENCODING="cp1252")


def run(script, *args):
    return subprocess.run([sys.executable, os.path.join(PKG, script), *args], env=LEGACY,
                          capture_output=True, timeout=60)


class ConsoleEncodingTests(unittest.TestCase):
    def test_installer_and_uninstaller_do_not_crash_on_cp1252(self):
        for script in ("install.py", "uninstall.py"):
            done = run(script)
            self.assertEqual(done.returncode, 2 if os.name != "nt" else done.returncode, script)
            self.assertNotIn(b"UnicodeEncodeError", done.stderr, script)

    def test_help_prints_the_default_destination_on_cp1252(self):
        # argparse %-formats help text: a bare %USERPROFILE% crashed --help (ValueError).
        for script in ("install.py", "uninstall.py"):
            done = run(script, "--help")
            self.assertEqual(done.returncode, 0, (script, done.stderr))
            self.assertIn(b"(default: %USERPROFILE%\\agent-", done.stdout, script)  # argparse wraps the rest
            self.assertNotIn(b"%%", done.stdout, script)
            self.assertNotIn(b"Traceback", done.stderr, script)

    def test_set_pin_still_prints_the_pin_on_cp1252(self):
        with tempfile.TemporaryDirectory() as tmp:
            done = run(os.path.join("approvals", "local_approval_page.py"), "set-pin",
                       "--pin-file", os.path.join(tmp, "pin.json"), "--pin", "123456")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn(b"123456", done.stdout)
            self.assertNotIn(b"UnicodeEncodeError", done.stderr)

    def test_server_still_serves_when_stdout_cannot_encode_its_banner(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = os.path.join(tmp, "approvals.json")
            pin = os.path.join(tmp, "pin.json")
            set_pin(pin)
            ApprovalStore(store)
            page = LocalApprovalPage(store, pin, approver="leo", port=0)
            real_stdout = sys.stdout
            sys.stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
            try:
                thread = threading.Thread(target=page.serve_forever, daemon=True)
                thread.start()
                for _ in range(200):
                    if page.server is not None:
                        break
                    time.sleep(0.01)
                time.sleep(0.1)
                self.assertTrue(thread.is_alive(), "serving thread died on the banner print")
                conn = http.client.HTTPConnection("127.0.0.1", page.server.server_port, timeout=10)
                conn.request("GET", "/")
                response = conn.getresponse()
                # Read the whole body before closing: closing with unread data makes the client
                # send RST, and the keep-alive server thread (waiting for the next request) then
                # prints ConnectionResetError / WinError 10054 (Candidate 2 W13).
                response.read()
                self.assertEqual(response.status, 200)
                conn.close()
            finally:
                sys.stdout = real_stdout
                if page.server is not None:
                    if thread.is_alive():  # shutdown() would block forever otherwise
                        page.server.shutdown()
                    page.server.server_close()
                thread.join(timeout=10)


if __name__ == "__main__":
    unittest.main()
