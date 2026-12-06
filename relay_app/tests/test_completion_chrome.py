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
S01 the send button renders only 1.5 s after the fill (a voice button before): waited for, clicked, delivered, no Enter
S02 a send button found by its label inside the form (no test id)    S03 no send button ever: not sent, no Enter, text kept
K01 hidden fallback textarea + visible editor: only the visible editor is filled and sent
K02 two visible editable boxes: ambiguous, nothing typed anywhere      K03 read-only inspection of the page structure
K04 the filled box was replaced before the click: no click             K05 editor document differs from the DOM text: refused
T01 the site empties the box but drops the message and shows an error: "page_abnormal", events recorded, no resend
T02 the click has no effect: "not_submitted" (our text still in the box)  T03 a normal click: events + "confirmed"
U01 field case: after the click the page re-renders, the user-message count DROPS (4 -> 3) and the new message has no
    data-search-result-target yet: confirmed as a new message of ours (no manual check, no resend)
U02 a reply starts generating but our message never appears: NOT confirmed
A01 a file given to the chat's hidden file input, the page shows its chip: uploaded     A02 no file input: dropped on the box
A03 the page shows nothing: "upload_not_shown_on_page"   A04 a .png whose bytes are not a PNG: refused before any upload
A05 Muse-like: only a thumbnail + remove button in a tray OUTSIDE the form, no file name; history images ignored
A06 ChatGPT-like sent message: the image sits next to the text bubble inside the same message container
A07 the thumbnail appears only after the wait: re-check finds it, nothing is added twice
C01 AVIF converted for real by Chrome's decoder to a PNG (64x48, PNG bytes) before it reaches the page's file input
B01 old Relay text in a new chat's box: recognised by its hash and emptied; B02 a user's draft: reported, never emptied
J10 a real reply with Markdown code fences, quotes, Chinese and 30 000 characters is read through the real MCP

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
POST = ("<script>const e=document.getElementById('prompt-textarea');document.getElementById('%s').addEventListener('click',(ev)=>{"
        "ev.preventDefault();const d=document.createElement('div');d.setAttribute('data-user-message-bubble','true');"
        "const t=document.createElement('div');t.setAttribute('data-search-result-target','');t.textContent=e.value;d.appendChild(t);"
        "document.querySelector('main').appendChild(d);e.value='';});</script>")
AVIF = "AAAAIGZ0eXBhdmlmAAAAAGF2aWZtaWYxbWlhZk1BMUIAAADrbWV0YQAAAAAAAAAhaGRscgAAAAAAAAAAcGljdAAAAAAAAAAAAAAAAAAAAAAOcGl0bQAAAAAAAQAAAB5pbG9jAAAAAEQAAAEAAQAAAAEAAAETAAAAogAAAChpaW5mAAAAAAABAAAAGmluZmUCAAAAAAEAAGF2MDFDb2xvcgAAAABqaXBycAAAAEtpcGNvAAAAFGlzcGUAAAAAAAAAQAAAADAAAAAQcGl4aQAAAAADCAgIAAAADGF2MUOBAAwAAAAAE2NvbHJuY2x4AAEADQAGgAAAABdpcG1hAAAAAAAAAAEAAQQBAoMEAAAAqm1kYXQSAAoJGBV/vaICGg0IMpIBRTHh4ZlAgggnlAAAAtvTytbEwrcvS4TITg6vbkYLKGptURB7taix3YzNf4ouf5PrkXO3wGv2MBbWXFVLLIlK3kEmDIWCLJEeTCbPHMqmPmaxoflUg3ep4hR38FHAa4ZIA+u7h2d08DVCVsv3PRmUd0CmMgnJgcAfrNqDL/MY/CfceJuZJRZEl7Lu49/IpnhaZNA="
UTURNS = "".join('<div data-message-author-role="user" data-message-id="u%d"><div data-user-message-bubble="true">'
                 '<div data-search-result-target>earlier %d</div></div></div><div data-response-body>answer %d</div>' % (i, i, i)
                 for i in range(3))
POSTCE = ("<script>const e=document.getElementById('%s');e.addEventListener('paste',(ev)=>{ev.preventDefault();"
          "e.textContent=ev.clipboardData.getData('text/plain');});document.getElementById('%s').addEventListener('click',(ev)=>{"
          "ev.preventDefault();const d=document.createElement('div');d.setAttribute('data-user-message-bubble','true');"
          "const t=document.createElement('div');t.setAttribute('data-search-result-target','');t.textContent=e.innerText;"
          "d.appendChild(t);document.querySelector('main').appendChild(d);e.textContent='';});</script>")
LAZY = ("<script>const e=document.getElementById('prompt-textarea');e.addEventListener('input',()=>{setTimeout(()=>{"
        "document.getElementById('slot').innerHTML='<button data-testid=\"send-button\" id=\"sb\">S</button>';"
        "document.getElementById('sb').addEventListener('click',(ev)=>{ev.preventDefault();const d=document.createElement('div');"
        "d.setAttribute('data-user-message-bubble','true');const t=document.createElement('div');"
        "t.setAttribute('data-search-result-target','');t.textContent=e.value;d.appendChild(t);"
        "document.querySelector('main').appendChild(d);e.value='';});},1500);});</script>")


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
    # send-button fixtures (S01-S03): a click on the button posts the box text as a user turn
    "s_lazy": ("", '<form><textarea id="prompt-textarea"></textarea><span id="slot">'
               '<button data-testid="composer-speech-button" aria-label="Start voice">V</button></span></form>', LAZY),
    "s_label": ("", '<form><textarea id="prompt-textarea"></textarea><button aria-label="提交消息 submit" id="go">S</button></form>',
                POST % "go"),
    "s_none": ("", '<form><textarea id="prompt-textarea"></textarea>'
               '<button data-testid="composer-speech-button" aria-label="Start voice">V</button></form>', ""),
    # message-box identification fixtures (K01-K05)
    "k_hidden": ("", '<form><textarea id="prompt-textarea" style="display:none"></textarea>'
                 '<div contenteditable="true" class="ProseMirror" id="pm"></div><button data-testid="send-button" id="kb">S</button></form>',
                 POSTCE % ("pm", "kb")),
    "k_two": ("", '<form><div contenteditable="true" id="a"></div></form><section><div contenteditable="true" id="b"></div></section>', ""),
    "k_swap": ("", '<form id="kf"><textarea id="prompt-textarea"></textarea><button data-testid="send-button" id="ks">S</button></form>',
               "<script>const f=document.getElementById('kf');f.querySelector('textarea').addEventListener('input',()=>{setTimeout(()=>{"
               "const n=document.createElement('textarea');n.id='prompt-textarea';n.value=f.querySelector('textarea').value;"
               "f.replaceChild(n,f.querySelector('textarea'));},50);});</script>" + POST % "ks"),
    "k_pm": ("", '<form><div contenteditable="true" id="pm2"></div><button data-testid="send-button">S</button></form>',
             "<script>document.getElementById('pm2').pmViewDesc={node:{textContent:'something else entirely'}};</script>"),
    # post-submit forensics fixtures (T01-T02)
    "t_drop": ("", '<form><textarea id="prompt-textarea"></textarea><button data-testid="send-button" id="td">S</button></form>',
               "<script>const e=document.getElementById('prompt-textarea');document.getElementById('td').addEventListener('click',(ev)=>{"
               "ev.preventDefault();e.value='';setTimeout(()=>{const a=document.createElement('div');a.setAttribute('role','alert');"
               "a.textContent='Something went wrong';document.body.appendChild(a);},300);});</script>"),
    "t_dead": ("", '<form><textarea id="prompt-textarea"></textarea><button type="button" data-testid="send-button" id="tx">S</button></form>', ""),
    # re-render fixtures (U01-U02): 3 earlier user messages with message ids
    "u_rerender": (UTURNS, '<form><textarea id="prompt-textarea"></textarea><button type="button" data-testid="send-button" id="ub">S</button></form>',
                   "<script>const e=document.getElementById('prompt-textarea');document.getElementById('ub').addEventListener('click',()=>{"
                   "const v=e.value;e.value='';const m=document.querySelector('main');m.removeChild(m.firstElementChild);"
                   "m.removeChild(m.firstElementChild);"
                   "const w=document.createElement('div');w.setAttribute('data-message-author-role','user');w.setAttribute('data-message-id','new-1');"
                   "const b=document.createElement('div');b.setAttribute('data-user-message-bubble','true');b.textContent=v;w.appendChild(b);"
                   "m.appendChild(w);});</script>"),
    "u_noturn": (UTURNS, '<form><textarea id="prompt-textarea"></textarea><button type="button" data-testid="send-button" id="un">S</button>'
                 '<button data-testid="stop-button" aria-label="Stop" style="display:none" id="st">x</button></form>',
                 "<script>const e=document.getElementById('prompt-textarea');document.getElementById('un').addEventListener('click',()=>{"
                 "e.value='';const r=document.createElement('div');r.setAttribute('data-response-body','');r.textContent='answering';"
                 "document.querySelector('main').appendChild(r);});</script>"),
    # attachment fixtures (A01-A04)
    "a_input": ("", '<form><div id="chips"></div><input type="file" id="fi" style="display:none"><textarea id="prompt-textarea"></textarea></form>',
                "<script>document.getElementById('fi').addEventListener('change',(ev)=>{for(const f of ev.target.files){"
                "const c=document.createElement('span');c.setAttribute('data-testid','attachment-chip');c.textContent=f.name+' '+f.size;"
                "document.getElementById('chips').appendChild(c);}});</script>"),
    "a_drop": ("", '<form><div id="chips2"></div><textarea id="prompt-textarea"></textarea></form>',
               "<script>const e=document.getElementById('prompt-textarea');e.addEventListener('drop',(ev)=>{ev.preventDefault();"
               "for(const f of ev.dataTransfer.files){const c=document.createElement('span');c.title=f.name;c.textContent='file';"
               "document.getElementById('chips2').appendChild(c);}});</script>"),
    "a_ignore": ("", '<form><input type="file" style="display:none"><textarea id="prompt-textarea"></textarea></form>', ""),
    "a_tray": ('<div data-message-author-role="user"><img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" width="60" height="60">'
               'old</div><div data-message-author-role="assistant">answer</div>',
               '<div id="wrap"><div id="tray"></div><form><input type="file" id="ti" style="display:none"><textarea id="prompt-textarea"></textarea></form></div>',
               "<script>document.getElementById('ti').addEventListener('change',(ev)=>{for(const f of ev.target.files){"
               "const u=URL.createObjectURL(f);const d=document.createElement('div');d.innerHTML='<img width=\"48\" height=\"48\">"
               "<button aria-label=\"删除\">x</button>';d.querySelector('img').src=u;document.getElementById('tray').appendChild(d);}});</script>"),
    "a_late": ("", '<div><div id="tray2"></div><form><input type="file" id="tl" style="display:none"><textarea id="prompt-textarea"></textarea></form></div>',
               "<script>document.getElementById('tl').addEventListener('change',()=>{setTimeout(()=>{const d=document.createElement('div');"
               "d.innerHTML='<img width=\"48\" height=\"48\" src=\"data:image/gif;base64,R0lGODlhAQABAAAAACw=\">';"
               "document.getElementById('tray2').appendChild(d);},3500);});</script>"),
    "a_sent": ('<article><div data-message-author-role="user" data-message-id="x1"><div data-user-message-bubble="true">'
               '<div data-search-result-target>我的问题</div></div></div><div class="imgs"><img width="120" height="90" '
               'src="data:image/gif;base64,R0lGODlhAQABAAAAACw="></div></article><article><div data-response-body>回答</div></article>',
               '<form><textarea id="prompt-textarea"></textarea></form>', ""),
    "b_old": ("", '<form><textarea id="prompt-textarea">旧会议里 Relay 没发出去的消息</textarea></form>', ""),
    "b_user": ("", '<form><textarea id="prompt-textarea">我自己写了一半的草稿</textarea></form>', ""),
    "a_conv": ("", '<form><div id="chipc"></div><input type="file" id="fc" style="display:none"><textarea id="prompt-textarea"></textarea></form>',
               "<script>document.getElementById('fc').addEventListener('change',async(ev)=>{for(const f of ev.target.files){"
               "const b=new Uint8Array(await f.slice(0,8).arrayBuffer());const c=document.createElement('span');"
               "c.setAttribute('data-testid','attachment-chip');c.textContent=f.name+'|'+f.type+'|'+(b[1]===0x50&&b[2]===0x4e&&b[3]===0x47?'PNGBYTES':'OTHER');"
               "document.getElementById('chipc').appendChild(c);}});</script>"),
    "j_fence": (TURNS % ('<div data-response-body>' + 'Here is code:\n```python\nprint("hi")\n```\n“中文”\'q\'\n'.replace('<', '&lt;')
                         + '长' * 30000 + '</div>'), FORM % "", ""),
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
        late = name.startswith(("f_", "s_", "k_", "t_", "u_", "a_", "b_"))              # fixture scripts run after the form exists
        body = "<!doctype html><html><body>%s<main>%s</main>%s</body></html>" % ("" if late else extra, turns,
                                                                                  form + (extra if late else ""))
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
        cls.results, cls.pages_by_name = {}, {}
        for name in PAGES:
            cls.cl.request("tools/call", {"name": "new_page", "arguments": {"url": cls.base + name, "background": True}})
        pages, _ = parse_pages(_text(cls.cl.request("tools/call", {"name": "list_pages", "arguments": {}})))
        for pid, url in pages:
            name = url.rsplit("/", 1)[-1]
            if name in PAGES:
                res = cls.cl.request("tools/call", {"name": "evaluate_script",
                                                    "arguments": {"pageId": pid, "function": P.state(cls.cfg)}})
                cls.results[name] = _json_of(_text(res))
                if name.startswith(("s_", "k_", "t_", "u_", "a_", "b_")):
                    cls.pages_by_name[name] = (pid, url)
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

    def send(self, name, wait_s=15.0, confirm_s=5):
        from relay_app.browser import Browser
        from relay_app.engine import file_log
        pid, url = self.pages_by_name[name]
        b = Browser(lambda: {"a1": {"url": url, "platform": "chatgpt"}}, P.load(), os.path.join(self.work, "none.jsonl"),
                    file_log, send_confirm_s=confirm_s, stable_s=0)
        b.client, b.submit_mode, b.submit_wait_s = self.cl, "click", wait_s
        b.write({"nonce": "n-" + name, "type": "send", "site": "a1", "text": "第一行\n第二行 hello", "session_id": "P"})
        env = b.wait("n-" + name, 30)["envelope"]
        return b, env

    def test_S01_lazy_button(self):
        b, env = self.send("s_lazy")
        sub = b.last_submit["a1"]
        self.assertEqual((env["delivery"], sub["method"], sub["selector"]), ("message_sent", "click", "s0"))
        self.assertGreaterEqual(sub["wait_ms"], 1000)
        self.assertNotIn("press_key", [t for t, _ in b.calls])

    def test_S02_label_button(self):
        b, env = self.send("s_label")
        self.assertEqual((env["delivery"], b.last_submit["a1"]["method"], b.last_submit["a1"]["selector"]),
                         ("message_sent", "click", "pattern"))

    def test_S03_no_button(self):
        b, env = self.send("s_none", wait_s=2)
        sub = b.last_submit["a1"]
        self.assertEqual((env["delivery"], env["error"], sub["method"], sub["reason"]),
                         ("not_sent", "send_button_missing_after_input", "not_submitted", "button_missing"))
        self.assertNotIn("press_key", [t for t, _ in b.calls])
        pid, _ = self.pages_by_name["s_none"]
        v = _json_of(_text(self.cl.request("tools/call", {"name": "evaluate_script", "arguments": {"pageId": pid, "function": READ}})))
        self.assertEqual(v["v"], "第一行\n第二行 hello")                # kept for the next try (reused, not retyped)

    def read_box(self, name, sel):
        pid, _ = self.pages_by_name[name]
        fn = "() => { const c = document.querySelector(%s); return {v: c.value !== undefined ? c.value : c.innerText}; }" % json.dumps(sel)
        return _json_of(_text(self.cl.request("tools/call", {"name": "evaluate_script", "arguments": {"pageId": pid, "function": fn}})))["v"]

    def test_K01_hidden_fallback(self):
        b, env = self.send("k_hidden")
        f = b.last_fill["a1"]
        self.assertEqual((env["delivery"], f["composer_pick"], f["composer_tag"], f["composer_id"]),
                         ("message_sent", "unique_valid", "div", "pm"))
        self.assertEqual(self.read_box("k_hidden", "textarea"), "")          # the hidden box was never used

    def test_K02_ambiguous(self):
        b, env = self.send("k_two", wait_s=1)
        self.assertEqual((env["delivery"], env["error"]), ("not_sent", "unsupported_chat_page"))
        self.assertEqual((self.read_box("k_two", "#a"), self.read_box("k_two", "#b")), ("", ""))

    def test_K03_inspect(self):
        from relay_app.browser import Browser
        from relay_app.engine import file_log
        pid, url = self.pages_by_name["k_hidden"]
        b = Browser(lambda: {"a1": {"url": url, "platform": "chatgpt"}}, P.load(), os.path.join(self.work, "none.jsonl"), file_log)
        b.client = self.cl
        calls = []
        orig = b._call
        b._call = lambda tool, args, aid: (calls.append(tool), orig(tool, args, aid))[1]
        out = b.inspect("a1")
        st = out["structure"]
        self.assertEqual((out["tabs_with_bound_url"], st["chosen"]["id"], st["chosen_reason"]), (1, "pm", "unique_valid"))
        self.assertEqual([c["rejected"] for c in st["composer_candidates"]], ["hidden", None])
        self.assertTrue(any(x["testid"] == "send-button" for x in st["send_candidates"]))
        self.assertEqual(set(calls), {"list_pages", "evaluate_script"})       # read-only tools only
        self.assertNotIn("第一行", json.dumps(out, ensure_ascii=False))

    def test_K04_box_replaced(self):
        b, env = self.send("k_swap", wait_s=2)
        sub = b.last_submit["a1"]
        self.assertEqual((env["delivery"], sub["method"], sub["reason"]), ("not_sent", "not_submitted", "composer_changed"))

    def test_K05_editor_state(self):
        b, env = self.send("k_pm", wait_s=1)
        self.assertEqual((env["delivery"], b.last_fill["a1"]["error"]), ("not_sent", "editor_state_mismatch"))

    def test_T01_dropped_by_the_site(self):
        b, env = self.send("t_drop", confirm_s=3)
        sub = b.last_submit["a1"]
        self.assertEqual((env["delivery"], sub["method"], sub["outcome"]), ("uncertain", "click", "page_abnormal"))
        self.assertEqual((sub["events"]["click_fired"], sub["events"]["click_default_prevented"],
                          sub["events"]["composer_len_right_after"]), (True, True, 0))
        self.assertTrue(any(e.get("alert") == "error" for e in sub["timeline"]))
        self.assertEqual(sub["pre"]["turns"], 0)
        self.assertNotIn("第一行", json.dumps(sub, ensure_ascii=False))

    def test_T02_click_without_effect(self):
        b, env = self.send("t_dead", confirm_s=2)
        sub = b.last_submit["a1"]
        self.assertEqual((env["delivery"], sub["outcome"]), ("uncertain", "not_submitted"))
        self.assertTrue(sub["timeline"][-1]["composer_holds_ours"])

    def test_T03_normal_click(self):
        b, env = self.send("s_label")
        sub = b.last_submit["a1"]
        self.assertEqual((env["delivery"], sub["outcome"], sub["events"]["click_fired"]), ("message_sent", "confirmed", True))

    def test_U01_count_drops_but_new_message_is_ours(self):
        b, env = self.send("u_rerender", confirm_s=4)
        sub = b.last_submit["a1"]
        self.assertEqual((env["delivery"], sub["outcome"], sub["match"]), ("message_sent", "confirmed", "exact+new_message"))
        self.assertLess(sub["timeline"][-1]["turns"], sub["before"] + 1)            # the count did not grow

    def test_U02_generating_is_not_delivery(self):
        b, env = self.send("u_noturn", confirm_s=3)
        self.assertEqual((env["delivery"], b.last_submit["a1"]["outcome"]), ("uncertain", "submitted_unconfirmed"))

    def browser_for(self, name):
        from relay_app.browser import Browser
        from relay_app.engine import file_log
        pid, url = self.pages_by_name[name]
        b = Browser(lambda: {"a1": {"url": url, "platform": "chatgpt"}}, P.load(), os.path.join(self.work, "none.jsonl"), file_log)
        b.client = self.cl
        return b

    def file(self, name, data):
        path = os.path.join(self.work, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64

    def test_A01_file_input(self):
        b = self.browser_for("a_input")
        self.assertIsNone(b.attach("a1", self.file("F0000abcd_marker-7731.png", self.PNG), wait_s=6))
        self.assertEqual((b.last_attach["a1"]["via"], b.last_attach["a1"]["named"]), ("file_input", True))
        pid, _ = self.pages_by_name["a_input"]
        chip = _json_of(_text(self.cl.request("tools/call", {"name": "evaluate_script", "arguments": {
            "pageId": pid, "function": "() => ({t: document.getElementById('chips').innerText})"}})))["t"]
        self.assertEqual(chip, "marker-7731.png %d" % len(self.PNG))           # the real file name and size arrived

    def test_A02_drop(self):
        b = self.browser_for("a_drop")
        self.assertIsNone(b.attach("a1", self.file("F0000abce_marker-7732.pdf", b"%PDF-1.4 test"), wait_s=6))
        self.assertEqual(b.last_attach["a1"]["via"], "drop")

    def test_A03_not_shown(self):
        b = self.browser_for("a_ignore")
        self.assertEqual(b.attach("a1", self.file("F0000abcf_marker-7733.jpg", b"\xff\xd8\xff\xe0" + b"0" * 40), wait_s=3),
                         "upload_not_shown_on_page")

    def test_A04_wrong_content(self):
        b = self.browser_for("a_input")
        self.assertEqual(b.attach("a1", self.file("F0000abd0_fake.png", b"not a png"), wait_s=2), "file_content_does_not_match_type")

    def test_A05_thumbnail_only_tray(self):
        b = self.browser_for("a_tray")
        self.assertIsNone(b.attach("a1", self.file("F0000abd1_x.png", self.PNG), wait_s=6))
        la = b.last_attach["a1"]
        self.assertEqual((la["named"], la["previews"], la["removes"], la["base"]), (False, 1, 1, {"previews": 0, "removes": 0}))

    def test_A06_sent_image_in_message_container(self):
        self.assertEqual(self.results["a_sent"]["last_user_attachments"], 1)

    def test_A07_late_thumbnail_recheck(self):
        b = self.browser_for("a_late")
        self.assertEqual(b.attach("a1", self.file("F0000abd2_y.png", self.PNG), wait_s=2), "upload_not_shown_on_page")
        base = b.last_attach["a1"]["base"]
        time.sleep(3)
        self.assertTrue(b.attach_recheck("a1", "y.png", base))
        pid, _ = self.pages_by_name["a_late"]
        n = _json_of(_text(self.cl.request("tools/call", {"name": "evaluate_script", "arguments": {
            "pageId": pid, "function": "() => ({n: document.querySelectorAll('#tray2 img').length})"}})))["n"]
        self.assertEqual(n, 1)                                          # not added twice

    def test_C01_avif_converted(self):
        import base64
        b = self.browser_for("a_conv")
        self.assertIsNone(b.attach("a1", self.file("F0000abd3_photo.avif", base64.b64decode(AVIF)), wait_s=6,
                                   convert="image/png"))
        self.assertEqual({k: b.last_attach["a1"]["converted"][k] for k in ("type", "width", "height")},
                         {"type": "image/png", "width": 64, "height": 48})
        pid, _ = self.pages_by_name["a_conv"]
        chip = _json_of(_text(self.cl.request("tools/call", {"name": "evaluate_script", "arguments": {
            "pageId": pid, "function": "() => ({t: document.getElementById('chipc').innerText})"}})))["t"]
        self.assertEqual(chip, "photo.png|image/png|PNGBYTES")          # a real PNG, not a renamed AVIF

    def test_B01_B02_old_text(self):
        from relay_app.browser import P_loose_hash
        b = self.browser_for("b_old")
        b.drafts = [{"agent": "a1", "hash": P_loose_hash("旧会议里 Relay 没发出去的消息")}]
        snap = b.composer_snapshot("a1")
        self.assertEqual((snap["text_len"] > 0, snap["loose_hash"] in {d["hash"] for d in b.drafts}), (True, True))
        self.assertEqual(b.composer_clear("a1", snap["loose_hash"])["text_len"], 0)
        u = self.browser_for("b_user")
        snap = u.composer_snapshot("a1")
        self.assertEqual(u.composer_clear("a1", "not-its-hash"), {"ok": False, "error": "changed"})   # hash must match
        self.assertEqual(self.read_box("b_user", "#prompt-textarea"), "我自己写了一半的草稿")              # untouched

    def test_J10_fences_and_long_reply_through_real_mcp(self):
        st = self.results["j_fence"]
        self.assertIn('```python', st["reply"])
        self.assertIn('print("hi")', st["reply"])
        self.assertIn("“中文”'q'", st["reply"])
        self.assertEqual(st["reply"].count("长"), 30000)

    def test_P10_identity_fields(self):
        st = self.results["hidden"]
        self.assertEqual((st["first_user"], st["last_user"], st["user_turns"]), ("first task", "our task", 2))
        self.assertTrue(st["completion"]["composer_ready"])
        self.assertNotIn("done", json.dumps(st["completion"]))          # signals are content-free


if __name__ == "__main__":
    unittest.main()
