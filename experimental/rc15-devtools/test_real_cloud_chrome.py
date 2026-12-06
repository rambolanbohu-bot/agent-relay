"""REAL upstream MCP + REAL headless Chrome, in a Linux cloud sandbox.

Opt-in. Skipped unless these environment variables are set:
  RC15_REAL_NODE    absolute path to node
  RC15_REAL_ENTRY   absolute path to the installed, version-pinned
                    chrome-devtools-mcp entry script
  RC15_REAL_CHROME  absolute path to a Chrome/Chromium binary
  RC15_REAL_EXT     absolute path to a COPY of transport/extension/ (under the
                    OS temp dir; upstream restricts file access to it)
This is NOT Windows evidence and NOT a chatgpt.com/muse.ai test: the pages
are a local fixture. It proves transport, parsing, isolation and the
service-worker/native-host signal against the real upstream server only.
"""
import http.server
import json
import os
import threading
import unittest

import time

from devtools_diagnostics import (check_console, check_dom, check_extension,
                                  check_network, check_pages, check_service_worker,
                                  collect, observe_reply_stability, soak,
                                  watch_service_worker)
from devtools_redact import find_leaks
from devtools_session import DevToolsSession

NEEDED = ("RC15_REAL_NODE", "RC15_REAL_ENTRY", "RC15_REAL_CHROME", "RC15_REAL_EXT")
EXT_ID = "jeelmedmciafjnfdpnjgbgipplcddhka"
PAGE = (b"<textarea id=prompt-textarea></textarea>"
        b"<button data-testid='send-button' disabled>Send</button>"
        b"<script>console.error('fixture-error');"
        b"fetch('/missing.json?token=abc123secret');</script>")


STREAM = (b"<div data-message-author-role='assistant' id=a>x</div>"
          b"<button data-testid='stop-button'>Stop</button>"
          b"<script>let n=1;setInterval(()=>{n++;document.getElementById('a').textContent="
          b"'reply '.repeat(n)},150)</script>")
DONE = (b"<div data-message-author-role='assistant'>final reply text</div>"
        b"<div id=composer contenteditable='true'></div>")


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(STREAM)
        elif self.path.startswith("/done"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(DONE)
        elif self.path.startswith("/index"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(PAGE)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):
        pass


@unittest.skipUnless(all(os.environ.get(k) for k in NEEDED),
                     "real cloud Chrome not configured (opt-in)")
class RealCloudChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        ext = os.environ["RC15_REAL_EXT"]
        cls.session = DevToolsSession(
            os.environ["RC15_REAL_NODE"], os.environ["RC15_REAL_ENTRY"],
            extra_flags=("--executablePath=" + os.environ["RC15_REAL_CHROME"],
                         "--chromeArg=--no-sandbox", "--chromeArg=--disable-crash-reporter",
                         "--chromeArg=--load-extension=" + ext,
                         "--chromeArg=--disable-features=DisableLoadExtensionCommandLineSwitch"),
            timeout=60)
        cls.session.start()

    @classmethod
    def tearDownClass(cls):
        cls.session.close()
        cls.server.shutdown()

    def test_capabilities_from_real_server(self):
        caps = self.session.capabilities()
        self.assertEqual(caps["state"], "ready")
        self.assertEqual(caps["observe_tools_missing"], [])
        self.assertTrue(caps["extensions"])
        self.assertFalse(caps["mutating_tools_callable"])

    def test_extension_and_service_worker_observed(self):
        self.assertEqual(check_extension(self.session, EXT_ID)["status"], "pass")
        pages = check_pages(self.session, EXT_ID)
        self.assertEqual(pages["status"], "pass")
        self.assertTrue(pages["own_service_worker_listed"])
        worker = check_service_worker(self.session, EXT_ID)
        self.assertEqual(worker["status"], "pass")
        # No native host is registered in this sandbox, so the real
        # extension must report exactly that.
        self.assertEqual(worker.get("host_signal"), "native_host_not_registered")

    def test_console_network_dom_redacted_on_fixture_page(self):
        url = "http://127.0.0.1:%d/index.html" % self.server.server_address[1]
        # Test-only navigation through the raw client: the product session
        # is observe-only and cannot navigate.
        self.session._client.request("tools/call", {
            "name": "new_page", "arguments": {"url": url}})
        text = self.session.call("list_pages")["text"]
        page_id = max(int(line.split(":")[0]) for line in text.splitlines()
                      if line[:1].isdigit())
        console = check_console(self.session, page_id)
        self.assertEqual(console["status"], "pass")
        self.assertGreaterEqual(console["by_type"].get("error", 0), 1)
        network = check_network(self.session, page_id)
        self.assertEqual(network["status"], "pass")
        self.assertIn("4xx", network["by_status"])
        dom = check_dom(self.session, page_id, "chatgpt")
        self.assertEqual(dom["status"], "pass")
        self.assertEqual(dom["dom"]["composer_count"] >= 1, True)
        self.assertTrue(dom["dom"]["send_present"] and dom["dom"]["send_disabled"])
        blob = json.dumps([console, network, dom])
        self.assertNotIn("abc123secret", blob)
        self.assertNotIn("fixture-error", blob)
        self.assertEqual(find_leaks([console, network, dom]), [])

    def open_fixture(self, name):
        url = "http://127.0.0.1:%d/%s" % (self.server.server_address[1], name)
        # Test-only navigation through the raw client; the product session cannot navigate.
        self.session._client.request("tools/call", {"name": "new_page", "arguments": {"url": url}})
        text = self.session.call("list_pages")["text"]
        return max(int(line.split(":")[0]) for line in text.splitlines() if line[:1].isdigit())

    def test_reply_generation_signal_streaming_vs_stable(self):
        stream = self.open_fixture("stream.html")
        result = observe_reply_stability(self.session, stream, "chatgpt", samples=3, interval=0.4)
        self.assertEqual(result["status"], "pass")
        self.assertEqual(result["stability"], "streaming")  # stop button present
        done = self.open_fixture("done.html")
        result = observe_reply_stability(self.session, done, "chatgpt", samples=3, interval=0.3)
        self.assertEqual(result["stability"], "stable")
        dom = check_dom(self.session, done, "chatgpt")
        self.assertEqual(dom["composer_kind"], "rich_contenteditable")
        self.assertIn(dom["dom"]["assistant_nodes"], (1,))
        self.assertIsInstance(dom["page_hidden"], bool)
        self.assertEqual(dom["selector_fallback_groups"], ["composer"])  # contenteditable only

    def test_reload_is_visible_to_diagnostics(self):
        page = self.open_fixture("index.html")
        before = check_console(self.session, page)["by_type"].get("error", 0)
        self.session._client.request("tools/call", {"name": "navigate_page", "arguments": {
            "pageId": page, "type": "reload"}})
        after = check_console(self.session, page)
        self.assertEqual(after["status"], "pass")
        self.assertGreaterEqual(before, 1)

    def test_diagnostics_do_not_open_close_or_reselect_pages(self):
        self.open_fixture("done.html")
        before = self.session.call("list_pages")["text"]
        for _ in range(3):
            collect(self.session, EXT_ID, "cloud_linux_headless")
        self.assertEqual(self.session.call("list_pages")["text"], before)

    def test_service_worker_watch_and_short_soak(self):
        watch = watch_service_worker(self.session, EXT_ID, samples=4, interval=0.2)
        self.assertEqual(watch["status"], "pass")
        self.assertEqual(watch["last_host_signal"], "native_host_not_registered")
        result = soak(self.session, EXT_ID, samples=8, interval=0.2)
        self.assertEqual((result["status"], result["ok_rounds"]), ("completed", 8))

    def test_full_collect_is_leak_free(self):
        report = collect(self.session, EXT_ID, "cloud_linux_headless")
        self.assertEqual(report["environment"], "cloud_linux_headless")
        self.assertEqual(find_leaks(report), [])


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(all(os.environ.get(k) for k in NEEDED),
                     "real cloud Chrome not configured (opt-in)")
class RealRecovery(unittest.TestCase):
    """Kills the real MCP server process and checks bounded recovery."""

    def make(self):
        return DevToolsSession(
            os.environ["RC15_REAL_NODE"], os.environ["RC15_REAL_ENTRY"],
            extra_flags=("--executablePath=" + os.environ["RC15_REAL_CHROME"],
                         "--chromeArg=--no-sandbox", "--chromeArg=--disable-crash-reporter"),
            timeout=60, sleep=lambda s: None)

    def test_killed_server_is_replaced_and_old_process_is_gone(self):
        session = self.make()
        session.start()
        try:
            self.assertEqual(check_pages(session, EXT_ID)["status"], "pass")
            old = session._client.proc
            old.kill()
            old.wait(timeout=10)
            self.assertEqual(check_pages(session, EXT_ID)["status"], "pass")
            self.assertEqual(session.state, "ready")
            self.assertIsNot(session._client.proc, old)
            self.assertIsNotNone(old.poll())
        finally:
            session.close()

    def test_unreachable_server_opens_the_circuit_without_hanging(self):
        session = DevToolsSession(os.environ["RC15_REAL_NODE"], "/nonexistent/entry.js",
                                  timeout=10, max_restarts=1, sleep=lambda s: None)
        started = time.monotonic()
        self.assertEqual(check_pages(session, EXT_ID)["status"], "unavailable")
        self.assertEqual(check_pages(session, EXT_ID)["status"], "unavailable")
        self.assertLess(time.monotonic() - started, 30)
        self.assertEqual(session.state, "unavailable")


TITLED = b"<title>Fixture (titled) page</title><p>x</p>"


class TitledHandler(Handler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(TITLED)


@unittest.skipUnless(all(os.environ.get(k) for k in NEEDED),
                     "real cloud Chrome not configured (opt-in)")
class RealLifecycle(unittest.TestCase):
    """W3 root causes against the real server: titled pages, launch race, profile reuse."""

    def test_fresh_profile_titled_tabs_and_single_owner(self):
        import shutil
        import tempfile
        from devtools_diagnostics import observe_service_worker
        from devtools_session import create_dedicated_profile
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), TitledHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        profile = create_dedicated_profile(os.path.join(tempfile.mkdtemp(), "profile"))
        flags = ("--executablePath=" + os.environ["RC15_REAL_CHROME"], "--chromeArg=--no-sandbox",
                 "--chromeArg=--disable-crash-reporter",
                 "--chromeArg=--load-extension=" + os.environ["RC15_REAL_EXT"],
                 "--chromeArg=--disable-features=DisableLoadExtensionCommandLineSwitch")
        session = DevToolsSession(os.environ["RC15_REAL_NODE"], os.environ["RC15_REAL_ENTRY"],
                                  extra_flags=flags, dedicated_profile=profile, timeout=60)
        session.start()
        try:
            report = collect(session, EXT_ID, "cloud_linux_headless", settle_seconds=30)
            self.assertEqual(report["checks"]["service_worker"]["status"], "pass")
            self.assertEqual(report["checks"]["service_worker"]["worker_state"], "active")
            self.assertTrue(report["checks"]["pages"]["only_internal_pages"])  # upstream about:blank
            url = "http://127.0.0.1:%d/t" % server.server_address[1]
            session._client.request("tools/call", {"name": "new_page", "arguments": {"url": url}})
            pages = check_pages(session, EXT_ID)
            self.assertEqual(pages["status"], "pass")  # was 'unparseable' with any titled tab
            self.assertEqual(pages["page_kinds"]["web_page"], 1)
            self.assertNotIn("Fixture", json.dumps(pages))
            second = DevToolsSession(os.environ["RC15_REAL_NODE"], os.environ["RC15_REAL_ENTRY"],
                                     extra_flags=flags, dedicated_profile=profile, timeout=60)
            second.start()
            try:
                summary, _ = observe_service_worker(second, EXT_ID, 10)
                self.assertEqual(summary["reason"], "profile_in_use")
            finally:
                second.close()
            self.assertEqual(check_pages(session, EXT_ID)["page_kinds"]["web_page"], 1)  # tab survived
        finally:
            session.close()
            server.shutdown()
            shutil.rmtree(os.path.dirname(profile), ignore_errors=True)
