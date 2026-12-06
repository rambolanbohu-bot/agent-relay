"""Browser transport scope, with a fake MCP client (no browser).

B1 only the bound agent's exact chat URL; missing or duplicate tabs are refused
B2 tools outside the allowlist are refused before any call
B9 background-only: no foreground tools are allowed, new_page always opens in the background, and
   no desktop-input library is used anywhere in relay_app
B10 attach: upload_file goes to the chat's own file input via a one-time label; snapshot text is
   not kept
B11 submit_mode "click": the site's own send button is clicked from page JavaScript; no CDP key
   event is sent (P0-03 option)
B8 V2 open_page: new_page only for the agent's own platform's new-chat / conversation URLs, in a
   background tab, and the new tab is pinned to that agent
B3 a reply is bound to our send only if the page's last user turn is our sent text
B4 a refusal before anything is typed is "not sent" (never UNCERTAIN), and nothing is typed
B5 the tab list shown to the user contains AI-platform tabs only
B6 page scripts embed the relay's text as a JSON literal (no script injection by quotes)
B7 new chat (https://chatgpt.com/) -> conversation URL after the first message: followed only in the
   pinned tab, only when its last user message is our text; a switch to another chat, a non-new
   start URL, or another tab with the same text is refused
"""
import json
import os
import re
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
        if params["name"] == "new_page":
            self.opened = params["arguments"]
            self.pages.append(params["arguments"]["url"])
            return {"content": [{"type": "text", "text": "ok"}]}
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
        for tool in ("select_page", "take_screenshot", "navigate_page", "list_network_requests", "close_page"):
            with self.assertRaises(Refused):
                b._call(tool, {}, "a1")
        self.assertEqual(b.client.calls, [])

    def test_B8_open_page(self):
        b = browser(["https://chatgpt.com/c/other"])
        for url in ("https://muse.ai/", "https://chatgpt.com/settings", "https://evil.example/"):
            with self.assertRaises(Refused):
                b.open_page("a1", url)
        self.assertNotIn("new_page", b.client.calls)
        pid, loaded = b.open_page("a1", "https://chatgpt.com/")
        self.assertEqual((pid, loaded, b.pins["a1"]), (2, "https://chatgpt.com/", 2))
        self.assertEqual(b.client.opened, {"url": "https://chatgpt.com/", "background": True})

    def test_B9_background_only(self):
        from relay_app import browser as BR
        self.assertFalse(BR.ALLOWED_TOOLS & BR.FOREGROUND_TOOLS)
        root = os.path.dirname(HERE)
        for dirpath, _, names in os.walk(root):
            if "node_modules" in dirpath:
                continue
            for n in names:
                if n.endswith((".py", ".js")) and n not in ("test_browser.py",):
                    with open(os.path.join(dirpath, n), encoding="utf-8") as fh:
                        src = fh.read()
                    bad = re.findall(r"import\s+(?:pyautogui|pynput|keyboard|mouse|win32api|autohotkey)|bringToFront\(|"
                                     r"SetForegroundWindow|keybd_event|_call\(\s*\"(?:select_page|click|hover|drag|fill|"
                                     r"fill_form|navigate_page)\"", src)
                    self.assertEqual(bad, [], n)
        b = browser(["https://chatgpt.com/c/other"])
        b.open_page("a1", "https://chatgpt.com/")
        self.assertIs(b.client.opened["background"], True)

    def test_B10_attach(self):
        import tempfile as tf
        f = tf.NamedTemporaryFile(delete=False, suffix=".pdf")
        f.write(b"%PDF-1.4 x")
        f.close()
        b = browser([URL], {"ok": True, "busy": False, "named": True})
        b.js_attach_max = 0                                        # the MCP upload_file path
        seen = {}
        orig = b.client.request

        def req(method, params):
            if params["name"] == "take_snapshot":
                label = re.search(r'"(agent-relay-upload-[0-9a-f]+)"', b.client.last_script).group(1)
                return {"content": [{"type": "text", "text": 'uid=1_1 RootWebArea "secret title"\n  uid=1_9 textbox "%s"' % label}]}
            if params["name"] == "upload_file":
                seen.update(params["arguments"])
            if params["name"] == "evaluate_script":
                b.client.last_script = params["arguments"]["function"]
            return orig(method, params)
        b.client.request = req
        self.assertIsNone(b.attach("a1", f.name, wait_s=5))
        self.assertEqual((seen["uid"], seen["filePaths"]), ("1_9", [f.name]))

    def test_B11_submit_click(self):
        b = browser([URL], {"ok": True, "user_turns": 0, "clicked": True, "last_user": None})
        b.submit_mode = "click"
        b.write({"nonce": "s1", "type": "send", "site": "a1", "text": "hi", "session_id": "P"})
        b.wait("s1", 1)
        self.assertNotIn("press_key", b.client.calls)
        b2 = browser([URL], {"ok": True, "user_turns": 0, "last_user": None})
        b2.write({"nonce": "s2", "type": "send", "site": "a1", "text": "hi", "session_id": "P"})
        b2.wait("s2", 1)
        self.assertIn("press_key", b2.client.calls)              # default unchanged: Enter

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


class Unavailable(unittest.TestCase):
    """B8 quota / error banner: send refused before typing (not sent); read reports it instead of waiting"""

    def test_B8(self):
        b = browser([URL], {"ok": False, "error": "agent_unavailable:quota"})
        b.write({"nonce": "s", "type": "send", "site": "a1", "text": "x"})
        env = b.wait("s", 1)["envelope"]
        self.assertEqual((env["ok"], env["delivery"], env["error"]), (False, "not_sent", "agent_unavailable:quota"))
        self.assertNotIn("press_key", b.client.calls)
        b = browser([URL], {"user_turns": 1, "last_user": "x", "reply": None, "streaming": False, "unavailable": "quota"})
        b.write({"nonce": "r", "type": "read_latest", "site": "a1", "session_id": "P"})
        self.assertEqual(b.wait("r", 1)["envelope"]["error"], "agent_unavailable:quota")
        self.assertIn('unavailable: unavailable()', P.probe(P.load()["chatgpt"]))   # model is read-only: no click tool
        self.assertNotIn("click", __import__("relay_app.browser", fromlist=["x"]).ALLOWED_TOOLS)


class Transition(unittest.TestCase):
    NEW, CONV = "https://chatgpt.com/", "https://chatgpt.com/c/abc-123"

    def make(self, url_after, last_user, bound=None, others=()):
        agents = {"a1": {"url": bound or self.NEW, "platform": "chatgpt"}}
        agents.update({"o%d" % i: {"url": u, "platform": "chatgpt"} for i, u in enumerate(others)})
        moved = []
        b = Browser(lambda: agents, P.load(), "/nonexistent", file_log, send_confirm_s=0.2, stable_s=0,
                    rebind=lambda aid, url: (agents[aid].update(url=url), moved.append(url)))
        b.client = FakeClient([bound or self.NEW, "https://chatgpt.com/c/other"],
                              {"user_turns": 1, "last_user": last_user, "reply": None, "streaming": False})
        self.assertEqual(b.page_id("a1"), 1)               # pinned on first unique match
        b.client.pages[0] = url_after                      # the tab navigated
        return b, agents, moved

    def test_B7_followed_when_verified(self):
        b, agents, moved = self.make(self.CONV, "our task")
        self.assertEqual(b.page_id("a1", expect="our task"), 1)
        self.assertEqual((agents["a1"]["url"], moved), (self.CONV, [self.CONV]))
        self.assertEqual(b.page_id("a1"), 1)               # now an exact match

    def test_first_turn_can_follow_one_verified_canonical_redirect(self):
        b, agents, moved = self.make(self.CONV, "our task")
        self.assertEqual(b.page_id("a1", expect="our task"), 1)
        canonical = "https://chatgpt.com/c/canonical"
        b.client.pages[0] = canonical
        self.assertEqual(b.page_id("a1", expect="our task"), 1)
        self.assertEqual(agents["a1"]["url"], canonical)
        b.client.pages[0] = "https://chatgpt.com/c/third"
        with self.assertRaises(Refused):
            b.page_id("a1", expect="our task")
        self.assertEqual(moved, [self.CONV, canonical])

    def test_gemini_page_refusal_is_definitely_not_sent(self):
        from transport.adapter import DEFINITELY_NOT_SENT
        self.assertIn("unsupported_chat_page", DEFINITELY_NOT_SENT)
        self.assertEqual(P.BUILTIN["gemini"]["composer"], ["rich-textarea [role='textbox'][contenteditable='true']"])

    def test_B7_refused_cases(self):
        for after, last, bound, others, why in (
                (self.CONV, "someone else's text", None, (), "chat_url_changed_unverified"),
                (self.CONV, "our task", None, (self.CONV,), "chat_tab_not_found"),          # held by another agent
                ("https://chatgpt.com/c/zzz", "our task", "https://chatgpt.com/c/start", (), "chat_tab_not_found"),
                ("https://chatgpt.com/library", "our task", None, (), "chat_tab_not_found")):
            b, agents, moved = self.make(after, last, bound, others)
            with self.assertRaises(Refused) as ctx:
                b.page_id("a1", expect="our task")
            self.assertEqual(str(ctx.exception), why, (after, bound, others))
            self.assertEqual(moved, [])
        with self.assertRaises(Refused):                   # without any expected text: never followed
            self.make(self.CONV, "our task")[0].page_id("a1")


if __name__ == "__main__":
    unittest.main()


def _sig(stop_found=0, stop_active=0, busy=False, composer_ready=True, replies=1):
    return {"stop_found": stop_found, "stop_visible": stop_active, "stop_enabled": stop_active,
            "stop_active": stop_active, "busy": busy, "composer_ready": composer_ready, "replies": replies,
            "reply_len": 5, "reply_hash": "x", "visibility": "hidden"}


class SeqClient(FakeClient):
    """evaluate_script answers with the next page state of a scripted sequence."""

    def __init__(self, pages, states):
        super().__init__(pages)
        self.states = list(states)

    def request(self, method, params):
        if params["name"] == "evaluate_script":
            self.calls.append("evaluate_script")
            st = self.states.pop(0) if len(self.states) > 1 else self.states[0]
            return {"content": [{"type": "text", "text": "```json\n%s\n```" % json.dumps(st)}]}
        return super().request(method, params)


def mcp_answer(value, after=""):
    """Exactly how chrome-devtools-mcp 1.15.0 prints an evaluate_script result (tools/script.js)."""
    return "Script ran on page and returned:\n```json\n%s\n```%s" % (json.dumps(value, ensure_ascii=False), after)


class Parse(unittest.TestCase):
    """J01-J06 AR-FIX-004: page answers are decoded as one JSON value from the fence, so ``` inside
    chat text no longer cuts them ("Unterminated string"); unreadable answers are content-free."""

    TEXTS = ["普通中文回复，带“引号”和 'single' quotes",
             "Markdown:\n```python\nprint(\"hi\")\n```\n结束",
             "```\n```json\n{\"fake\": 1}\n```",
             "多行\n\n- 列表\n> 引用\n\\ 反斜杠 \t tab",
             "长" * 50000 + "```" + "尾"]

    def test_J01_markdown_fences_quotes_chinese_long(self):
        from relay_app.browser import _json_of
        for t in self.TEXTS:
            v = {"reply": t, "last_user": t, "user_turns": 3}
            self.assertEqual(_json_of(mcp_answer(v)), v, t[:30])

    def test_J02_other_sections_after_the_value(self):
        from relay_app.browser import _json_of
        v = {"reply": "a ``` b"}
        self.assertEqual(_json_of(mcp_answer(v, "\n## Console messages\n```\nerror x\n```")), v)

    def test_J03_incomplete_answer_is_reported_without_content(self):
        from relay_app.browser import _json_of, PageAnswerError
        broken = mcp_answer({"reply": "秘密内容 secret"})[:-12]                # cut inside the value
        with self.assertRaises(PageAnswerError) as ctx:
            _json_of(broken)
        e = ctx.exception
        self.assertEqual((e.kind, e.length), ("truncated", len(broken)))
        self.assertNotIn("秘密", str(e))
        self.assertNotIn("secret", str(e))
        with self.assertRaises(PageAnswerError) as ctx:
            _json_of("Script ran on page and returned:\n```json\nundefined\n```")
        self.assertEqual(ctx.exception.kind, "undefined")

    def test_J04_read_only_scripts_are_retried(self):
        b = browser([URL])
        good = {"user_turns": 1, "last_user": "x", "reply": None}
        answers = [mcp_answer(good)[:-15], mcp_answer(good)]
        orig = b.client.request

        def req(method, params):
            if params["name"] == "evaluate_script":
                b.client.calls.append("evaluate_script")
                return {"content": [{"type": "text", "text": answers.pop(0) if len(answers) > 1 else answers[0]}]}
            return orig(method, params)
        b.client.request = req
        self.assertEqual(b.script("a1", P.state)[1], good)
        self.assertEqual((b.parse_log[-1]["script"], b.parse_log[-1]["retried"]), ("state", True))

    def test_J05_scripts_that_change_the_page_are_never_re_run(self):
        from relay_app.browser import PageAnswerError
        b = browser([URL])
        n = {"insert": 0, "submit": 0}
        orig = b.client.request

        def req(method, params):
            if params["name"] == "evaluate_script":
                f = params["arguments"]["function"]
                n["submit" if "best.el.click()" in f else "insert"] += 1
                return {"content": [{"type": "text", "text": mcp_answer({"ok": True})[:-10]}]}
            return orig(method, params)
        b.client.request = req
        for fn in (P.insert, P.submit):
            with self.assertRaises(PageAnswerError):
                b.script("a1", fn, {"text": "t", "own": [], "nonce": "n"})
        self.assertEqual(n, {"insert": 1, "submit": 1})

    def test_J06_unreadable_answer_during_send(self):
        """Before submit -> definitely not sent; while the click may have happened -> uncertain."""
        b = browser([URL])
        orig = b.client.request
        b.client.request = lambda m, p: {"content": [{"type": "text", "text": mcp_answer({"ok": True})[:-10]}]} \
            if p["name"] == "evaluate_script" else orig(m, p)
        b.write({"nonce": "j1", "type": "send", "site": "a1", "text": "hi", "session_id": "P"})
        env = b.wait("j1", 1)["envelope"]
        self.assertEqual((env["delivery"], env["error"]), ("not_sent", "relay_internal_error_before_submit"))
        self.assertNotIn("press_key", b.client.calls)
        self.assertIn("page_answer_unreadable:truncated", b.error_log[-1]["error"])


class Completion(unittest.TestCase):
    """C01-C08 reply completion is judged from several signals (P0, Business evidence: every
    snapshot was 'still generating' although ChatGPT had finished)."""

    def read(self, *states, b=None):
        log = os.path.join(tempfile.mkdtemp(), "d.jsonl")
        file_log.append_record(log, {"kind": "message", "project_id": "P", "message_id": "m-1", "send_nonce": "n-1",
                                     "recipient": "a1", "content": "our task", "status": "sent"})
        if b is None:
            b = browser([URL], ledger=log)
        b.ledger_path = log
        b.client = SeqClient([URL], [dict(user_turns=1, last_user="our task", streaming=False, **s) for s in states])
        b.write({"nonce": "r", "type": "read_latest", "site": "a1", "session_id": "P"})
        env = b.wait("r", 1)["envelope"]
        return env, b.last_completion["a1"]["reason"]

    def test_C01_hidden_or_unrelated_stop_button_does_not_block(self):
        # stop_found > 0 but none visible + enabled + in the composer area (the page script decides)
        s = {"reply": "done", "completion": _sig(stop_found=2, stop_active=0)}
        env, why = self.read(s, s)
        self.assertEqual((env["found"], env["streaming"], env["reply_to_nonce"], why), (True, False, "n-1", "complete"))

    def test_C02_active_stop_button_means_generating(self):
        s = {"reply": "partial", "completion": _sig(stop_found=1, stop_active=1)}
        env, why = self.read(s, s)
        self.assertEqual((env["streaming"], why), (True, "stop_active"))

    def test_C03_text_still_changing(self):
        env, why = self.read({"reply": "part", "completion": _sig()}, {"reply": "part two", "completion": _sig()})
        self.assertEqual((env["streaming"], why), (True, "text_changing"))

    def test_C04_stable_text_is_not_enough_while_busy_or_composer_unusable(self):
        env, why = self.read({"reply": "x", "completion": _sig(busy=True)}, {"reply": "x", "completion": _sig(busy=True)})
        self.assertEqual((env["streaming"], why), (True, "busy_marker"))
    def test_C09_unusable_composer_does_not_block_a_finished_reply(self):
        """Field evidence: same text and hash, stop_active 0, busy false, composer_ready false.
        The reply completes after one more stable read (no early cut-off), never waits forever."""
        b = browser([URL])
        b.extra_stable_s = 0
        s = {"reply": "x", "completion": dict(_sig(composer_ready=False), composer_reason="hidden")}
        env, why = self.read(s, s, b=b)
        self.assertEqual((env["streaming"], why), (True, "stable_wait"))
        env, why = self.read(s, s, b=b)
        self.assertEqual((env["streaming"], why), (False, "complete"))
        changed = {"reply": "x y", "completion": dict(_sig(composer_ready=False), reply_hash="other", reply_len=3)}
        env, why = self.read(changed, changed, b=b)                  # the text grew since: wait again
        self.assertEqual(why, "stable_wait")

    def test_C05_two_answers_to_choose(self):
        env, why = self.read({"reply": None, "choice_required": True, "completion": _sig(replies=2)})
        self.assertEqual((env.get("error"), why), ("answer_choice_required", "choice_required"))

    def test_C06_background_tab_is_not_a_signal(self):
        s = {"reply": "done", "completion": dict(_sig(), visibility="hidden")}
        env, why = self.read(s, s)
        self.assertEqual(why, "complete")

    def test_C07_no_reply_yet(self):
        env, why = self.read({"reply": None, "completion": _sig(replies=0)})
        self.assertEqual((env["found"], why), (False, "no_reply_yet"))

    def test_C08_submit_method_recorded(self):
        b = browser([URL], {"ok": True, "user_turns": 0, "clicked": False, "reason": "button_missing", "last_user": None})
        b.submit_mode, b.submit_wait_s = "click", 0.5
        b.write({"nonce": "s9", "type": "send", "site": "a1", "text": "hi", "session_id": "P"})
        b.wait("s9", 1)
        self.assertEqual(b.last_submit["a1"]["method"], "not_submitted")     # no enabled button: never Enter
        self.assertNotIn("press_key", b.client.calls)


class Delivery(unittest.TestCase):
    """D01-D05 delivery evidence (P0: avoid asking the user to confirm deliveries)."""

    def b(self, *states):
        b = browser([URL])
        b.client = SeqClient([URL], list(states))
        return b

    def test_D01_formatting_and_shortened_bubble_still_match(self):
        from relay_app.browser import matches
        ours = "【#3 Muse（成员）· 10:02】\n第一点\n\n第二点 " + "细节" * 60
        self.assertEqual(matches(ours.replace("\n\n", "\n"), ours), "exact")
        self.assertEqual(matches(ours.replace("\n", ""), ours), "compact")
        self.assertEqual(matches(ours[:120] + "…", ours), "prefix")
        self.assertIsNone(matches(ours[:40], ours))                    # too short to be evidence
        self.assertIsNone(matches("【#4 Muse（成员）· 10:03】\n别的", ours))

    def test_D02_send_confirmed_despite_rendering_difference(self):
        text = "line one\n\nline two"
        b = self.b({"ok": True, "user_turns": 3}, {"user_turns": 4, "last_user": "line one line two"})
        b.write({"nonce": "s1", "type": "send", "site": "a1", "text": text, "session_id": "P"})
        env = b.wait("s1", 1)["envelope"]
        self.assertEqual(env["delivery"], "message_sent")
        self.assertEqual(b.delivery_log[-1]["evidence"], "exact")

    def test_D03_verify_sent(self):
        b = self.b({"user_turns": 4, "last_user": "our text", "reply": "AI is answering", "composer_empty": True})
        res, ev = b.verify_delivery("a1", "our text", before=3)
        self.assertEqual((res, ev["match"], ev["reply_after"]), ("sent", "exact", True))

    def test_D04_verify_not_sent_only_when_box_holds_our_text(self):
        from relay_app.browser import fnv, norm2
        held = {"user_turns": 3, "last_user": "older", "composer_empty": False, "composer_hash": fnv(norm2("our  text")),
                "completion": _sig(replies=0)}
        self.assertEqual(self.b(held).verify_delivery("a1", "our text", before=3)[0], "not_sent_candidate")
        self.assertIsNone(self.b(held).verify_delivery("a1", "our text", before=None)[0])     # turn count unknown
        busy = dict(held, completion=_sig(stop_found=1, stop_active=1))
        self.assertIsNone(self.b(busy).verify_delivery("a1", "our text", before=3)[0])       # page not idle
        b = self.b({"user_turns": 3, "last_user": "older", "composer_empty": True, "composer_hash": fnv("")})
        self.assertEqual(b.verify_delivery("a1", "our text", before=3), (None, "no_new_user_turn_composer_empty_idle"))

    def test_D06_prefix_needs_position(self):
        from relay_app.browser import is_ours
        ours = "【#3 Muse（成员）· 10:02】\n" + "细节" * 80
        short = ours[:100] + "…"
        self.assertIsNone(is_ours(short, ours))                          # a prefix alone is never enough
        self.assertIsNone(is_ours(short, ours, turns=5, expect_turns=4))
        self.assertEqual(is_ours(short, ours, turns=4, expect_turns=4), "prefix+position")
        b = self.b({"user_turns": 5, "last_user": short, "composer_empty": True})
        self.assertEqual(b.verify_delivery("a1", ours, before=3), (None, "newest_user_message_differs"))
        b = self.b({"user_turns": 4, "last_user": short, "composer_empty": True})
        self.assertEqual(b.verify_delivery("a1", ours, before=3)[1]["match"], "prefix+position")
        b = self.b({"user_turns": 4, "last_user": short, "composer_empty": True})
        self.assertEqual(b.verify_delivery("a1", ours, before=None), (None, "newest_user_message_differs"))

    def test_D07_drafts_persist_with_owner(self):
        path = os.path.join(tempfile.mkdtemp(), "drafts.json")
        b = browser([URL])
        b.load_drafts(path)
        b._remember_draft("a1", "abc", {"nonce": "n1", "session_id": "M-1"})
        b2 = browser([URL])
        b2.load_drafts(path)                                    # after a restart
        self.assertEqual([(d["agent"], d["hash"], d["meeting"], d["nonce"]) for d in b2.drafts], [("a1", "abc", "M-1", "n1")])
        b2._forget_draft("a1", "abc")
        b3 = browser([URL])
        b3.load_drafts(path)
        self.assertEqual(b3.drafts, [])

    def test_D08_internal_error_before_submit_is_not_sent(self):
        b = browser([URL], "not an object")                 # an unexpected page answer
        b.write({"nonce": "e1", "type": "send", "site": "a1", "text": "hi", "session_id": "P"})
        env = b.wait("e1", 1)["envelope"]
        self.assertEqual((env["delivery"], env["error"]), ("not_sent", "relay_internal_error_before_submit"))
        self.assertEqual((b.error_log[-1]["stage"], b.error_log[-1]["op"]), ("before_submit", "send"))
        from transport.adapter import DEFINITELY_NOT_SENT
        self.assertIn("relay_internal_error_before_submit", DEFINITELY_NOT_SENT)

    def test_D05_other_new_message_is_not_ours(self):
        b = self.b({"user_turns": 4, "last_user": "the user typed something else", "composer_empty": True})
        self.assertEqual(b.verify_delivery("a1", "our text", before=3), (None, "newest_user_message_differs"))
