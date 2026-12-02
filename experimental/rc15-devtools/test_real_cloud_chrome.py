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

from devtools_diagnostics import (check_console, check_dom, check_extension,
                                  check_network, check_pages, check_service_worker,
                                  collect)
from devtools_redact import find_leaks
from devtools_session import DevToolsSession

NEEDED = ("RC15_REAL_NODE", "RC15_REAL_ENTRY", "RC15_REAL_CHROME", "RC15_REAL_EXT")
EXT_ID = "jeelmedmciafjnfdpnjgbgipplcddhka"
PAGE = (b"<textarea id=prompt-textarea></textarea>"
        b"<button data-testid='send-button' disabled>Send</button>"
        b"<script>console.error('fixture-error');"
        b"fetch('/missing.json?token=abc123secret');</script>")


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/index"):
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

    def test_full_collect_is_leak_free(self):
        report = collect(self.session, EXT_ID, "cloud_linux_headless")
        self.assertEqual(report["environment"], "cloud_linux_headless")
        self.assertEqual(find_leaks(report), [])


if __name__ == "__main__":
    unittest.main()
