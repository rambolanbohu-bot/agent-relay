"""Reply-completion page script in a REAL Chrome through the REAL chrome-devtools-mcp
(fixture pages with ChatGPT's live structure; not the real site).

P01 hidden stop button (display:none) does not count          P02 stop inside aria-hidden
P03 disabled stop button does not count                         P04 unrelated 'stop' outside the composer
P05 transparent (opacity 0) stop button                         P06 visible, enabled stop in the composer = generating
P07 two visible answers after the last user message = choice    P08 nested answer bodies = one answer
P09 a busy marker on the reply                                  P10 first / last user message for session identity
P11 a hidden fallback box next to a usable editor = ready       P12 a disabled box: reason, and the next send refuses
F01 rich editor: Markdown text pasted as plain text, verified     F02 rich editor that turns Markdown into lists: "loose" match
F03 the user's own draft in the box: refused, draft untouched     F04 this transaction's text already in the box: reused, not doubled
F05 Relay's own earlier unsent text: replaced by the new text     F06 an editor that changes the text: mismatch with lengths / hashes

Skipped when Chrome or the MCP server is not available (RELAY_TEST_CHROME=<chrome binary>).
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
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from relay_app import platforms as P  # noqa: E402
from relay_app.browser import StdioClient, _json_of, _text, find_entry, negotiate, parse_pages  # noqa: E402

CHROME = os.environ.get("RELAY_TEST_CHROME", "/usr/local/bin/chrome")
TURNS = ('<div data-user-message-bubble="true"><div data-search-result-target>first task</div></div>'
         '<div data-response-body>answer one</div>'
         '<div data-user-message-bubble="true"><div data-search-result-target>our task</div></div>%s')
FORM = '<form><textarea id="prompt-textarea"></textarea>%s</form>'
STOP = '<button data-testid="stop-button" aria-label="Stop"%s>Stop</button>'
PAGES = {
    "hidden": (TURNS % '<div data-response-body>done</div>', FORM % (STOP % ' style="display:none"'), ""),
    "aria": (TURNS % '<div data-response-body>done</div>', FORM % ('<div aria-hidden="true">%s</div>' % (STOP % "")), ""),
    "disabled": (TURNS % '<div data-response-body>done</div>', FORM % (STOP % " disabled"), ""),
    "unrelated": (TURNS % '<div data-response-body>done</div>', FORM % "", '<header><button aria-label="停止">停止</button></header>'),
    "transparent": (TURNS % '<div data-response-body>done</div>', FORM % (STOP % ' style="opacity:0"'), ""),
    "active": (TURNS % '<div data-response-body>partial</div>', FORM % (STOP % ""), ""),
    "choice": (TURNS % '<div data-response-body>A</div><div data-response-body>B</div>', FORM % "", ""),
    "nested": (TURNS % '<div data-response-body>outer <div data-response-body>inner</div></div>', FORM % "", ""),
    "cready": (TURNS % '<div data-response-body>done</div>',
               '<form><textarea id="prompt-textarea" style="display:none"></textarea><div contenteditable="true"></div></form>', ""),
    "cdisabled": (TURNS % '<div data-response-body>done</div>', '<form><textarea id="prompt-textarea" disabled></textarea></form>', ""),
    # message-box fixtures (F01-F06); RICH* mimic a ProseMirror-style editor
    "f_paste": ("", '<form><div id="prompt-textarea" contenteditable="true"></div><button data-testid="send-button">S</button></form>',
                "<script>const e=document.getElementById('prompt-textarea');e.addEventListener('paste',(ev)=>{ev.preventDefault();"
                "e.innerHTML=ev.clipboardData.getData('text/plain').split('\\n').map(l=>'<p>'+l.replace(/</g,'&lt;')+'</p>').join('');});</script>"),
    "f_rules": ("", '<form><div id="prompt-textarea" contenteditable="true"></div></form>',
                "<script>const e=document.getElementById('prompt-textarea');e.addEventListener('input',()=>{"
                "if(e.dataset.done)return;e.dataset.done=1;const ls=e.innerText.split('\\n');"
                "e.innerHTML=ls.map(l=>/^(?:- |\\d+\\. )/.test(l)?'<ul><li>'+l.replace(/^(?:- |\\d+\\. )/,'')+'</li></ul>':'<p>'+l+'</p>').join('');});</script>"),
    "f_draft": ("", '<form><textarea id="prompt-textarea">我自己的草稿，还没写完</textarea></form>', ""),
    "f_reuse": ("", '<form><textarea id="prompt-textarea">%s</textarea></form>', ""),
    "f_own": ("", '<form><textarea id="prompt-textarea">旧的未发送文本 old unsent</textarea></form>', ""),
    "f_trunc": ("", '<form><textarea id="prompt-textarea"></textarea><button data-testid="send-button" disabled>S</button></form>',
                "<script>const e=document.getElementById('prompt-textarea');e.addEventListener('input',()=>{"
                "if(!e.dataset.cut){e.dataset.cut=1;e.value=e.value.slice(0,-3);}});</script>"),
    "busy": (TURNS % '<article><div data-response-body class="result-streaming">partial</div></article>', FORM % "", ""),
}


MD = "【#7 Muse（成员）· 10:02】\n1. 先试点\n- **重点**：控制预算\n> 引用 \u00a0原文\n结尾 ✓"
READ = "() => { const c = document.querySelector('#prompt-textarea'); return {v: c.value !== undefined ? c.value : c.innerText}; }"


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        name = self.path.strip("/").split("/")[-1]
        if name not in PAGES:
            self.send_response(404)
            self.end_headers()
            return
        turns, form, extra = PAGES[name]
        if name == "f_reuse":
            form = form % MD
        body = "<!doctype html><html><body>%s<main>%s</main>%s</body></html>" % (extra if not name.startswith("f_") else "",
                                                                                  turns, form + (extra if name.startswith("f_") else ""))
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *a):
        pass


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@unittest.skipUnless(os.path.isfile(CHROME) and find_entry(None), "needs Chrome and chrome-devtools-mcp")
class PageScript(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="relay-cc-")
        sport, dbg = free_port(), free_port()
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", sport), Site)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.chrome = subprocess.Popen([CHROME, "--headless=new", "--no-sandbox", "--no-first-run",
                                       "--remote-debugging-port=%d" % dbg, "--user-data-dir=" + os.path.join(cls.work, "p"),
                                       "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                urllib.request.urlopen("http://127.0.0.1:%d/json/version" % dbg, timeout=2)
                break
            except OSError:
                time.sleep(0.2)
        cls.cl = StdioClient("node", find_entry(None), 120, ("--browserUrl=http://127.0.0.1:%d" % dbg,
                                                             "--no-usage-statistics", "--no-performance-crux"))
        negotiate(cls.cl)
        cls.base = "http://127.0.0.1:%d/c/" % sport
        cls.cfg = P.BUILTIN["chatgpt"]
        cls.results = {}
        for name in PAGES:
            cls.cl.request("tools/call", {"name": "new_page", "arguments": {"url": cls.base + name, "background": True}})
        pages, _ = parse_pages(_text(cls.cl.request("tools/call", {"name": "list_pages", "arguments": {}})))
        for pid, url in pages:
            name = url.rsplit("/", 1)[-1]
            if name in PAGES:
                res = cls.cl.request("tools/call", {"name": "evaluate_script",
                                                    "arguments": {"pageId": pid, "function": P.state(cls.cfg)}})
                cls.results[name] = _json_of(_text(res))
                if name.startswith("f_"):
                    from relay_app.browser import fnv, loose
                    own = [fnv(loose("旧的未发送文本 old unsent"))] if name == "f_own" else []
                    ins = cls.cl.request("tools/call", {"name": "evaluate_script", "arguments": {
                        "pageId": pid, "function": P.insert(cls.cfg, {"text": MD, "own": own})}})
                    after = cls.cl.request("tools/call", {"name": "evaluate_script",
                                                          "arguments": {"pageId": pid, "function": READ}})
                    cls.results[name] = (_json_of(_text(ins)), _json_of(_text(after))["v"])
                if name == "cdisabled":
                    ins = cls.cl.request("tools/call", {"name": "evaluate_script",
                                                        "arguments": {"pageId": pid, "function": P.insert(cls.cfg, "hi")}})
                    cls.results["cdisabled_insert"] = _json_of(_text(ins))

    @classmethod
    def tearDownClass(cls):
        cls.cl.close()
        cls.chrome.terminate()
        cls.chrome.wait(10)
        cls.srv.shutdown()
        shutil.rmtree(cls.work, ignore_errors=True)

    def sig(self, name):
        return self.results[name]["completion"]

    def test_P01_P05_ignored_stop_buttons(self):
        for name in ("hidden", "aria", "disabled", "unrelated", "transparent"):
            st = self.results[name]
            self.assertGreaterEqual(st["completion"]["stop_found"], 1, name)
            self.assertEqual((st["completion"]["stop_active"], st["streaming"], st["reply"]), (0, False, "done"), name)

    def test_P06_active_stop(self):
        st = self.results["active"]
        self.assertEqual((st["completion"]["stop_active"], st["streaming"]), (1, True))

    def test_P07_choice(self):
        st = self.results["choice"]
        self.assertEqual((st["choice_required"], st["reply"], st["completion"]["replies"]), (True, None, 2))

    def test_P08_nested(self):
        st = self.results["nested"]
        self.assertEqual((st["choice_required"], st["completion"]["replies"]), (False, 1))

    def test_P09_busy(self):
        st = self.results["busy"]
        self.assertEqual((st["completion"]["busy"], st["streaming"]), (True, True))

    def test_P11_P12_composer(self):
        self.assertEqual((self.sig("cready")["composer_ready"], self.sig("cready")["composer_reason"]), (True, None))
        self.assertEqual((self.sig("cdisabled")["composer_ready"], self.sig("cdisabled")["composer_reason"]),
                         (False, "disabled"))
        self.assertFalse(self.results["cdisabled"]["streaming"])           # a finished reply is not "generating"
        self.assertEqual(self.results["cdisabled_insert"], {"ok": False, "error": "composer_not_ready",
                                                            "composer_reason": "disabled"})

    def test_F01_F06_fill_and_verify(self):
        from relay_app.browser import matches
        r, v = self.results["f_paste"]
        self.assertEqual((r["ok"], r["stage"], r["method"], r["composer_kind"], r["send_button"]),
                         (True, "fill", "paste", "contenteditable", "enabled"))
        self.assertEqual(matches(v, MD), "exact")
        r, v = self.results["f_rules"]
        self.assertEqual((r["ok"], r["match"], r["method"]), (True, "loose", "insertText"))
        r, v = self.results["f_draft"]
        self.assertEqual((r["ok"], r["error"], r["stage"]), (False, "composer_has_other_text", "precheck"))
        self.assertEqual(v, "我自己的草稿，还没写完")                      # untouched
        r, v = self.results["f_reuse"]
        self.assertEqual((r["ok"], r["stage"], r["method"]), (True, "reuse", "reuse"))
        self.assertEqual(v, MD)                                       # not filled twice
        r, v = self.results["f_own"]
        self.assertEqual((r["ok"], r["stage"]), (True, "replace_own"))
        self.assertEqual(matches(v, MD), "exact")
        r, v = self.results["f_trunc"]
        self.assertEqual((r["ok"], r["error"], r["send_button"]), (False, "composer_fill_mismatch", "disabled"))
        self.assertEqual((r["expected_len"] - r["actual_len"], r["expected_hash"] != r["actual_hash"]), (3, True))
        self.assertNotIn("先试点", json.dumps(r, ensure_ascii=False))          # diagnostics are content-free

    def test_P10_identity_fields(self):
        st = self.results["hidden"]
        self.assertEqual((st["first_user"], st["last_user"], st["user_turns"]), ("first task", "our task", 2))
        self.assertTrue(st["completion"]["composer_ready"])
        self.assertNotIn("done", json.dumps(st["completion"]))          # signals are content-free


if __name__ == "__main__":
    unittest.main()
