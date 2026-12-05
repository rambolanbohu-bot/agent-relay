"""Scope limits of the MCP transport, with a fake MCP client (no browser).

T1 only the exact configured chat URL is used; missing or duplicate tabs are refused
T2 tools outside the allowlist are refused before any call
T3 a reply is bound to our send only if the page's last user turn is exactly our sent text
T4 a refusal before typing is reported as definitely not sent (never UNCERTAIN)
"""
import hashlib
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "orchestrator"))
import file_log  # noqa: E402
from mcp_transport import McpTransport, TransportRefused  # noqa: E402

URL = "https://chatgpt.com/c/test-1"


class FakeClient:
    def __init__(self, pages, state=None):
        self.pages, self.state, self.calls = pages, state or {}, []

    def request(self, method, params):
        name = params["name"]
        self.calls.append(name)
        if name == "list_pages":
            lines = ["## Pages"] + ["%d: %s" % (i, u) for i, u in enumerate(self.pages, 1)]
            return {"content": [{"type": "text", "text": "\n".join(lines)}]}
        if name == "evaluate_script":
            return {"content": [{"type": "text", "text": "```json\n%s\n```" % json.dumps(self.state)}]}
        return {"content": [{"type": "text", "text": "ok"}]}


def transport(pages, state=None, ledger=None):
    return McpTransport(FakeClient(pages, state), {"chatgpt": URL}, ledger or "/nonexistent", file_log,
                        send_confirm_s=0.2, stable_s=0)


class Tests(unittest.TestCase):
    def test_T1_exact_url_only(self):
        self.assertEqual(transport(["https://chatgpt.com/c/other", URL]).page_id("chatgpt"), 2)
        for pages, reason in (([URL + "?x=1", "https://chatgpt.com/c/test-12"], "chat_tab_not_found"),
                              ([URL, URL], "chat_tab_ambiguous")):
            with self.assertRaises(TransportRefused) as ctx:
                transport(pages).page_id("chatgpt")
            self.assertEqual(str(ctx.exception), reason)
        with self.assertRaises(TransportRefused):
            transport([URL]).page_id("muse")                       # not configured

    def test_T2_tool_allowlist(self):
        t = transport([URL])
        for tool in ("take_snapshot", "take_screenshot", "navigate_page", "list_network_requests"):
            with self.assertRaises(TransportRefused):
                t._call(tool, {}, "chatgpt")
        self.assertEqual(t.client.calls, [])

    def test_T3_reply_bound_only_to_our_send(self):
        tmp = tempfile.mkdtemp()
        log = os.path.join(tmp, "d.jsonl")
        file_log.send_intent(log, "P", "m-1", "n-1", hashlib.sha256(b"ours").hexdigest(), 4, extra={"site": "chatgpt"})
        file_log.append_record(log, {"kind": "message", "project_id": "P", "message_id": "m-1", "send_nonce": "n-1",
                                     "content": "ours", "status": "sent"})
        for last_user, bound in (("ours", "n-1"), ("someone else's text", None)):
            t = transport([URL], {"user_turns": 1, "last_user": last_user, "reply": "R", "streaming": False}, log)
            t.write({"nonce": "r", "type": "read_latest", "site": "chatgpt", "session_id": "P"})
            env = t.wait("r", 1)["envelope"]
            self.assertEqual((env["found"], env["reply_to_nonce"]), (True, bound), last_user)

    def test_T4_refusal_before_typing_is_not_sent(self):
        t = transport([])
        t.write({"nonce": "s", "type": "send", "site": "chatgpt", "text": "x"})
        env = t.wait("s", 1)["envelope"]
        self.assertEqual((env["ok"], env["delivery"]), (False, "not_sent"))
        self.assertTrue(env["error"].startswith("no_tab_for_site:"))
        self.assertNotIn("type_text", t.client.calls)


if __name__ == "__main__":
    unittest.main()
