"""Unit tests using a fake MCP transport; not real Chrome acceptance."""
import unittest
from devtools_probe import probe, ProbeError, FLAGS

class FakeClient:
    def __init__(self, missing=False, error=False, empty=False, protocol="2025-03-26"):
        self.calls = []
        self.missing, self.error, self.empty, self.protocol = missing, error, empty, protocol
    def request(self, method, params=None, notify=False):
        self.calls.append((method, params, notify))
        if method == "initialize":
            return {"protocolVersion": self.protocol}
        if method == "tools/list":
            return {"tools": [{"name": "list_pages"}] +
                    ([] if self.missing else [{"name": "list_extensions"}])}
        if method == "tools/call":
            return {"isError": self.error, "content": [] if self.empty else
                    [{"type": "text", "text": "private fixture data"}]}

class ProbeTests(unittest.TestCase):
    def test_success_redacted(self):
        client = FakeClient()
        report = probe(client)
        self.assertEqual(report["status"], "pass")
        self.assertNotIn("private", str(report))
        self.assertEqual([c[1]["name"] for c in client.calls if c[0] == "tools/call"],
                         ["list_extensions", "list_pages"])
    def test_missing_tools(self):
        client = FakeClient(missing=True)
        with self.assertRaisesRegex(ProbeError, "required_tools_missing"):
            probe(client)
        self.assertFalse(any(c[0] == "tools/call" for c in client.calls))
    def test_tool_error(self):
        with self.assertRaisesRegex(ProbeError, "tool_failed"):
            probe(FakeClient(error=True))
    def test_empty_response(self):
        with self.assertRaisesRegex(ProbeError, "tool_failed"):
            probe(FakeClient(empty=True))
    def test_unknown_protocol(self):
        with self.assertRaisesRegex(ProbeError, "unsupported_protocol"):
            probe(FakeClient(protocol="unknown"))
    def test_isolated_flags(self):
        self.assertIn("--isolated", FLAGS)
        self.assertIn("--no-usage-statistics", FLAGS)
        self.assertFalse(any(x.startswith(("--autoConnect", "--browserUrl", "--wsEndpoint"))
                             for x in FLAGS))

if __name__ == "__main__":
    unittest.main()
