"""W9 option A against REAL Chrome (+ the pinned chrome-devtools-mcp): opt-in.

Linux cloud and the Windows CI job run this; neither is a user-machine acceptance.
Env: RC15_REAL_CHROME (Chrome binary), RC15_REAL_NODE, RC15_REAL_ENTRY (pinned MCP entry);
RC15_REAL_EXT (optional copy of the extension). Local fixture pages only, no accounts.
"""
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

import devtools_browser as b
from devtools_diagnostics import check_pages
from devtools_session import DevToolsSession, DevToolsUnavailable, build_flags, create_dedicated_profile

NEEDED = ("RC15_REAL_CHROME", "RC15_REAL_NODE", "RC15_REAL_ENTRY")
EXT_ID = "jeelmedmciafjnfdpnjgbgipplcddhka"
LINUX = sys.platform.startswith("linux")


class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<title>relay fixture</title><p>x</p>")

    def log_message(self, *a):
        pass


def _read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def available():
    return all(os.environ.get(k) for k in NEEDED)


if os.environ.get("RC15_REAL_REQUIRED") and not available():  # CI: a silent skip must not look green
    raise RuntimeError("RC15_REAL_REQUIRED is set but %s are not all set" % ", ".join(NEEDED))


@unittest.skipUnless(available(), "real Chrome / MCP not configured (opt-in)")
class RealControlledBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="rc15-cb-")
        cls.profile = create_dedicated_profile(os.path.join(cls.tmp, "profile"))
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.lease = b.start(os.environ["RC15_REAL_CHROME"], cls.profile, headless=True, no_sandbox=LINUX,
                            extension_dir=os.environ.get("RC15_REAL_EXT"))

    @classmethod
    def tearDownClass(cls):
        try:
            b.stop(cls.profile)
        finally:
            cls.server.shutdown()
            cls.server.server_close()
            shutil.rmtree(cls.tmp, ignore_errors=True)

    def session(self):
        return DevToolsSession(os.environ["RC15_REAL_NODE"], os.environ["RC15_REAL_ENTRY"],
                               browser_profile=self.profile, timeout=60, sleep=lambda s: None)

    def same_browser(self):
        lease = b.verify(self.profile)
        self.assertEqual((lease["pid"], lease["create"], lease["session"]),
                         (self.lease["pid"], self.lease["create"], self.lease["session"]))
        return lease

    def attached(self):
        for _ in range(20):  # sockets close asynchronously after a kill
            now = b.attachment(self.lease)
            if now == getattr(self, "_last", None):
                return now
            self._last = now
            time.sleep(0.25)
        return now

    def test_1_lifecycle_independent_of_mcp(self):
        s = self.session()
        s.start()
        try:
            url = "http://127.0.0.1:%d/relay-tab" % self.server.server_address[1]
            s._client.request("tools/call", {"name": "new_page", "arguments": {"url": url}})  # test-only tab
            before = check_pages(s, EXT_ID)
            self.assertEqual(before["status"], "pass")
            self.assertGreaterEqual(before["page_kinds"]["web_page"], 1)
            seen = b.default_platform().cmdlines("chrome.exe" if os.name == "nt" else b.CHROME_NAMES)
            self.assertEqual(self.attached(), {"mcp_clients": 1, "devtools_clients": 1, "browser_processes": 1},
                             "chrome command lines seen=%d, mentioning the profile=%d, main=%d" % (
                                 len(seen), sum(b._mentions(c, "--user-data-dir=", self.lease["profile"]) for c in seen),
                                 sum("--type=" not in c for c in seen)))
            # MCP force-killed: the browser stays, same identity, tab kept.
            s._client.proc.kill()
            s._client.proc.wait(timeout=10)
            time.sleep(3)
            self.same_browser()
            self.assertEqual(self.attached(), {"mcp_clients": 0, "devtools_clients": 0, "browser_processes": 1})
            # Next diagnostic call: a NEW MCP connects to the SAME browser; no second browser.
            again = check_pages(s, EXT_ID)
            self.assertEqual(again["status"], "pass")
            self.assertEqual(again["page_kinds"]["web_page"], before["page_kinds"]["web_page"])
            self.same_browser()
            self.assertEqual(self.attached(), {"mcp_clients": 1, "devtools_clients": 1, "browser_processes": 1})
        finally:
            s.close()  # normal MCP exit
        time.sleep(2)
        self.same_browser()
        self.assertEqual(self.attached()["mcp_clients"], 0)

    def test_2_restart_after_normal_exit_reconnects_the_same_browser(self):
        s = self.session()
        s.start()
        try:
            self.assertEqual(check_pages(s, EXT_ID)["status"], "pass")
        finally:
            s.close()
        self.same_browser()

    def test_3_wrong_process_identity_is_refused(self):
        lease = dict(self.lease)
        path = os.path.join(self.profile, b.LEASE_NAME)
        original = _read(path)
        try:
            for change, reason in ((dict(pid=os.getpid()), "browser_pid_reused"),
                                   (dict(create="0"), "browser_pid_reused"),
                                   (dict(session="0" * 32), "browser_session_mismatch"),
                                   (dict(port=1), "port_file_not_this_launch")):
                with open(path, "w", encoding="utf-8") as handle:
                    json.dump(dict(lease, **change), handle)
                with self.assertRaises(DevToolsUnavailable) as ctx:
                    b.verify(self.profile)
                self.assertEqual(ctx.exception.reason, reason, change)
                with self.assertRaises(DevToolsUnavailable) as ctx:  # and MCP never gets spawned
                    self.session()
                self.assertTrue(ctx.exception.reason.startswith("browser_identity_unverified:"))
        finally:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(original)
        self.same_browser()

    def test_4_port_owned_by_another_process_or_not_loopback_is_refused(self):
        port_file = os.path.join(self.profile, b.PORT_FILE)
        lease_file = os.path.join(self.profile, b.LEASE_NAME)
        original = (_read(port_file), _read(lease_file))
        for bind, reason in (("127.0.0.1", "debug_port_owner_mismatch"), ("0.0.0.0", "debug_port_not_loopback")):
            sock = socket.socket()
            sock.bind((bind, 0))
            sock.listen(1)
            port = sock.getsockname()[1]
            try:
                with open(port_file, "w", encoding="utf-8") as handle:
                    handle.write("%d\n%s\n" % (port, self.lease["ws_path"]))
                with open(lease_file, "w", encoding="utf-8") as handle:
                    json.dump(dict(self.lease, port=port), handle)
                with self.assertRaises(DevToolsUnavailable) as ctx:
                    b.verify(self.profile)
                self.assertEqual(ctx.exception.reason, reason)
            finally:
                sock.close()
                with open(port_file, "w", encoding="utf-8") as handle:
                    handle.write(original[0])
                with open(lease_file, "w", encoding="utf-8") as handle:
                    handle.write(original[1])
        self.same_browser()

    def test_5_stale_port_file_is_refused(self):
        port_file = os.path.join(self.profile, b.PORT_FILE)
        stat = os.stat(port_file)
        try:
            os.utime(port_file, (stat.st_atime, self.lease["started"] - 3600))
            with self.assertRaises(DevToolsUnavailable) as ctx:
                b.verify(self.profile)
            self.assertEqual(ctx.exception.reason, "port_file_stale_or_missing")
        finally:
            os.utime(port_file, (stat.st_atime, stat.st_mtime))
        self.same_browser()

    def test_6_a_browser_this_launcher_did_not_start_is_refused(self):
        """Marker + forged lease for a Chrome started WITHOUT our session switch."""
        prof = create_dedicated_profile(os.path.join(self.tmp, "foreign"))
        exe = b.verify_chrome(os.environ["RC15_REAL_CHROME"])["path"]
        args = [exe, "--user-data-dir=" + prof, "--remote-debugging-port=0", "--headless=new"] + \
            (["--no-sandbox"] if LINUX else [])
        proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                pf = b._read_port_file(prof)
                if pf:
                    break
                time.sleep(0.2)
            info = b.default_platform().proc_info(proc.pid)
            forged = {"schema": b.LEASE_SCHEMA, "session": "a" * 32, "pid": proc.pid, "create": info["create"],
                      "exe": exe, "profile": b.verify_profile(prof), "port": pf["port"], "ws_path": pf["ws_path"],
                      "started": time.time() - 30}
            with open(os.path.join(prof, b.LEASE_NAME), "w", encoding="utf-8") as handle:
                json.dump(forged, handle)
            with self.assertRaises(DevToolsUnavailable) as ctx:
                b.verify(prof)
            self.assertEqual(ctx.exception.reason, "browser_session_mismatch")
            with self.assertRaises(DevToolsUnavailable):
                b.stop(prof)  # never kills a browser it cannot prove is its own
            self.assertIsNone(proc.poll())
        finally:
            proc.kill()
            proc.wait(timeout=10)

    def test_7_links_junctions_and_daily_locations_are_refused(self):
        if os.name == "nt":
            junction = os.path.join(self.tmp, "junction")
            subprocess.run(["cmd", "/c", "mklink", "/J", junction, self.profile], check=True, capture_output=True)
            target = junction
        else:
            target = os.path.join(self.tmp, "link")
            os.symlink(self.profile, target)
        with self.assertRaises(DevToolsUnavailable) as ctx:
            b.verify_profile(target)
        self.assertIn(ctx.exception.reason, ("profile_path_has_link", "profile_path_resolves_elsewhere"))
        for daily in (("Google", "Chrome", "User Data", "Profile 9"), ("Microsoft", "Edge", "User Data", "T")):
            fake = os.path.join(self.tmp, *daily)
            os.makedirs(fake)
            with open(os.path.join(fake, ".agent-relay-test-profile"), "w", encoding="utf-8") as handle:
                json.dump({"schema": "agent-relay-test-profile-v1"}, handle)  # forged marker
            with self.assertRaises(DevToolsUnavailable) as ctx:
                b.verify_profile(fake)
            self.assertEqual(ctx.exception.reason, "profile_is_daily_browser_location")

    def test_9_browser_closed_under_a_live_session_then_restarted(self):
        """W8e: MCP never starts a browser itself; after browser-start the next call re-verifies."""
        prof = create_dedicated_profile(os.path.join(self.tmp, "w8e"))
        chrome = os.environ["RC15_REAL_CHROME"]
        first = b.start(chrome, prof, headless=True, no_sandbox=LINUX)
        s = DevToolsSession(os.environ["RC15_REAL_NODE"], os.environ["RC15_REAL_ENTRY"], browser_profile=prof,
                            timeout=60, sleep=lambda x: None)
        platform = b.default_platform()
        try:
            s.start()
            self.assertFalse(s.call("list_pages")["is_error"])
            platform.terminate(first["pid"], force=True)  # the window is closed / the browser dies
            child = b._CHILDREN.pop(first["pid"], None)
            if child is not None:
                child.wait(timeout=30)  # reap: the launcher process is its parent here
            time.sleep(4)  # let the MCP notice the closed connection
            try:
                self.assertTrue(s.call("list_pages")["is_error"])  # upstream: "Could not connect to Chrome"
            except DevToolsUnavailable:
                pass
            self.assertEqual(platform.browser_processes(b.verify_profile(prof)), 0)  # MCP did not launch one
            second = b.start(chrome, prof, headless=True, no_sandbox=LINUX)
            spawns = s.spawns
            self.assertFalse(s.call("list_pages")["is_error"])
            self.assertEqual(s.spawns, spawns + 1)  # dropped and re-verified, no reset needed
            self.assertEqual(b.attachment(second)["mcp_clients"], 1)
            self.assertNotEqual(second["session"], first["session"])
        finally:
            s.close()
            b.stop(prof)

    def test_8_arbitrary_endpoints_cannot_be_requested(self):
        for flag in ("--browserUrl=http://127.0.0.1:9222", "--wsEndpoint=ws://127.0.0.1:1/devtools/browser/x",
                     "--autoConnect", "--userDataDir=" + self.profile):
            with self.assertRaises(DevToolsUnavailable):
                build_flags((flag,))
        with self.assertRaises(DevToolsUnavailable):
            DevToolsSession("n", "e", extra_flags=("--chromeArg=--no-sandbox",), browser_profile=self.profile)


if __name__ == "__main__":
    unittest.main()
