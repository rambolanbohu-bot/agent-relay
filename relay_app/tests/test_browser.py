"""Browser transport scope, with a fake MCP client (no browser).

B1 only the bound agent's exact chat URL; missing or duplicate tabs are refused
B2 tools outside the allowlist are refused before any call
B3 a reply is bound to our send only if the page's last user turn is our sent text
B4 a refusal before anything is typed is "not sent" (never UNCERTAIN), and nothing is typed
B5 the tab list shown to the user contains AI-platform tabs only
B6 page scripts embed the relay's text as a JSON literal (no script injection by quotes)
"""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from relay_app import platforms as P  # noqa: E402
from relay_app.browser import Browser, Refused  # noqa: E402
from relay_app.engine import file_log  # noqa: E402

URL = "https://chatgpt.com/c/test-1"


class FakeClient:
    def __init__(self, pages, state=None):
        self.pages, self.state, self.calls = pages, state or {}, []

    def alive(self):
        return True

    def request(self, method, params):
        self.calls.append(params["name"])
        if params["name"] == "list_pages":
            return {"content": [{"type": "text", "text": "\n".join(
                ["## Pages"] + ["%d: %s" % (i, u) for i, u in enumerate(self.pages, 1)])}]}
        if params["name"] == "evaluate_script":
            return {"content": [{"type": "text", "text": "```json\n%s\n```" % json.dumps(self.state)}]}
        return {"content": [{"type": "text", "text": "ok"}]}


def browser(pages, state=None, ledger="/nonexistent"):
    b = Browser(lambda: {"a1": {"url": URL, "platform": "chatgpt"}}, P.load(), ledger, file_log,
                send_confirm_s=0.2, stable_s=0)
    b.client = FakeClient(pages, state)
    return b


class Tests(unittest.TestCase):
    def test_B1_exact_url_only(self):
        self.assertEqual(browser(["https://chatgpt.com/c/other", URL]).page_id("a1"), 2)
        for pages, reason in (([URL + "?x=1", URL + "2"], "chat_tab_not_found"), ([URL, URL], "chat_tab_ambiguous")):
            with self.assertRaises(Refused) as ctx:
                browser(pages).page_id("a1")
            self.assertEqual(str(ctx.exception), reason)

    def test_B2_tool_allowlist(self):
        b = browser([URL])
        for tool in ("take_snapshot", "take_screenshot", "navigate_page", "list_network_requests", "new_page"):
            with self.assertRaises(Refused):
                b._call(tool, {}, "a1")
        self.assertEqual(b.client.calls, [])

    def test_B3_reply_binding(self):
        log = os.path.join(tempfile.mkdtemp(), "d.jsonl")
        file_log.append_record(log, {"kind": "message", "project_id": "P", "message_id": "m-1", "send_nonce": "n-1",
                                     "recipient": "a1", "content": "our\n  text", "status": "sent"})
        for last_user, bound in (("our text", "n-1"), ("someone else's text", None)):
            b = browser([URL], {"user_turns": 1, "last_user": last_user, "reply": "R", "streaming": False}, log)
            b.write({"nonce": "r", "type": "read_latest", "site": "a1", "session_id": "P"})
            env = b.wait("r", 1)["envelope"]
            self.assertEqual((env["found"], env["reply_to_nonce"]), (True, bound), last_user)

    def test_B4_refusal_before_typing(self):
        b = browser([])
        b.write({"nonce": "s", "type": "send", "site": "a1", "text": "x"})
        env = b.wait("s", 1)["envelope"]
        self.assertEqual((env["ok"], env["delivery"]), (False, "not_sent"))
        self.assertNotIn("press_key", b.client.calls)

    def test_B5_tab_list_filtered(self):
        b = browser([URL, "https://mail.example.com/inbox", "https://claude.ai/chat/x"])
        self.assertEqual([t["url"] for t in b.bindable_tabs()], [URL, "https://claude.ai/chat/x"])

    def test_B6_text_is_a_json_literal(self):
        src = P.insert(P.load()["chatgpt"], 'a"; alert(1); "')
        self.assertIn(json.dumps('a"; alert(1); "'), src)


if __name__ == "__main__":
    unittest.main()
