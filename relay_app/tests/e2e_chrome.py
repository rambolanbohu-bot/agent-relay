#!/usr/bin/env python3
"""V2 end-to-end meeting test through the console's HTTP API, with a REAL Chrome and the REAL
official chrome-devtools-mcp 1.15.0, against SYNTHETIC local chat pages (no real AI site, no
account). Hosts chatgpt.com.localtest / muse.ai.localtest map to a local server. This is a
development aid; it is not real-site acceptance.

    python relay_app/tests/e2e_chrome.py --chrome <chrome binary> [--out <dir>]
"""
import argparse
import base64
import http.server
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from relay_app import server  # noqa: E402

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>%(title)s</title>
<style>.turn{white-space:pre-wrap}</style></head><body>
<nav>PRIVATE-SIDEBAR-TITLE-DO-NOT-READ</nav><main id="t">%(seed)s</main>
<header><button aria-haspopup="menu" type="button">即时</button></header>
<form id="f"><div id="chips"></div><input type="file" id="up" multiple style="display:none"><textarea id="prompt-textarea"></textarea></form>
<script>
// GPT: the live ChatGPT structure from the Business patch; MUSE: role attributes and a "You:" label
const NAME = %(name)r, CHAT = %(chat)r, GPT = %(gpt)s, t = document.getElementById('t'), box = document.getElementById('prompt-textarea');
let k = 0, files = [];
function turn(role, text) {
  const d = document.createElement('div'); d.className = 'turn';
  if (GPT && role === 'user') { d.setAttribute('data-user-message-bubble', 'true'); const s = document.createElement('div');
    s.setAttribute('data-search-result-target', ''); s.textContent = text; d.appendChild(s); t.appendChild(d); return s; }
  if (GPT) { d.setAttribute('data-response-body', ''); d.textContent = text; t.appendChild(d); return d; }
  d.setAttribute('data-message-author-role', role); d.textContent = role === 'user' ? 'You: ' + text : text; t.appendChild(d); return d; }
document.getElementById('up').addEventListener('change', (e) => {
  for (const f of e.target.files) { const c = document.createElement('span'); c.setAttribute('role', 'progressbar'); c.textContent = f.name;
    document.getElementById('chips').appendChild(c); files.push(f.name); setTimeout(() => c.removeAttribute('role'), 1200); } });
function answer(p, att) {
  k++;
  const heads = [...p.matchAll(/【#(\\d+) ([^·】]+)/g)];
  const last = heads.length ? heads[heads.length - 1] : null;
  let full;
  if (p.includes('用户请求结束')) full = '/final 上线方案\\n## 方案\\n先做小范围试点（' + NAME + '）。\\n## 验收标准\\n两周内 100 名用户。';
  else full = NAME + ' 第' + k + '次发言：回应 #' + (last ? last[1] + ' ' + last[2].trim() : '?') + '。建议先试点，再扩大范围。' +
    (att.length ? '我收到了附件：' + att.join('、') + '。' : '');
  const stop = document.createElement('button'); stop.setAttribute('data-testid', 'stop-button'); stop.setAttribute('aria-label', 'Stop');
  stop.textContent = 'Stop'; document.getElementById('f').appendChild(stop);
  const out = turn('assistant', ''); const w = full.split(''); let i = 0;
  const iv = setInterval(() => { i += 4; out.textContent = w.slice(0, i).join(''); if (i >= w.length) { clearInterval(iv); stop.remove(); } }, 1200 / (w.length / 4));
}
box.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault();
  const v = box.value.trim(); if (!v) return; box.value = ''; const att = files; files = [];
  document.getElementById('chips').textContent = '';
  // a slow page: the message box empties at once, the user message appears only 6 s later
  const slow = v.includes('慢速渲染') ? 6000 : 0;
  setTimeout(() => { const u = turn('user', v);
    if (GPT) for (const n of att) { const ch = document.createElement('span'); ch.setAttribute('data-testid', 'file-chip');
      ch.textContent = n; u.parentElement.appendChild(ch); }
    // like ChatGPT: a new chat at "/" gets its conversation URL after the first message
    if (location.pathname === '/') setTimeout(() => history.pushState({}, '', CHAT + Math.random().toString(36).slice(2, 8)), 150);
    setTimeout(() => answer(v, att), 300); }, slow); } });
</script></body></html>"""


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        gpt = host.startswith("chatgpt")
        name, chat = ("ChatGPT-Syn", "/c/conv-") if gpt else ("Muse-Syn", "/chat/conv-")
        if self.path == "/c/private":
            page = PAGE % dict(title="PRIVATE-TAB-TITLE", name="x", chat=chat, gpt="true" if gpt else "false",
                               seed='<div data-user-message-bubble="true"><div data-search-result-target>'
                                    'PRIVATE-OTHER-CHAT-CONTENT-DO-NOT-READ</div></div>')
        elif self.path == "/":
            page = PAGE % dict(title="chat", name=name, chat=chat, seed="", gpt="true" if gpt else "false")
        else:                                            # an old conversation is gone: the site shows its home page
            self.send_response(302)
            self.send_header("Location", "/")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(page.encode())

    def log_message(self, *a):
        pass


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Console:
    def __init__(self, data_dir):
        port = free_port()
        self.app = server.App(data_dir)
        self.app.registry.allow_http = True
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), server.make_handler(self.app, port))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:%d" % port

    def get(self, path):
        return json.load(urllib.request.urlopen(self.base + path, timeout=60))

    def post(self, path, body=None, token=True):
        req = urllib.request.Request(self.base + path, json.dumps(body or {}).encode(), method="POST",
                                     headers={"Content-Type": "application/json",
                                              **({"X-Relay-Token": self.app.token} if token else {})})
        try:
            return json.load(urllib.request.urlopen(req, timeout=180))
        except urllib.error.HTTPError as e:
            return {"http": e.code, **json.load(e)}

    def until(self, mid, fn, timeout=240, what=""):
        end = time.time() + timeout
        while time.time() < end:
            v = self.get("/api/meetings/" + mid)
            if fn(v):
                return v
            time.sleep(0.5)
        raise RuntimeError("timeout %s: %s %s" % (what, v["m"]["status"], [e["text"] for e in v["notices"]][-6:]))

    def close(self):
        self.srv.shutdown()
        self.app.meetings._stop_thread()
        self.app.browser.disconnect()


def page_turns(dbg):
    """Test tooling: every turn on the two meeting tabs, read with a separate MCP client."""
    from relay_app.browser import StdioClient, negotiate, find_entry, _text, _json_of
    cl = StdioClient("node", find_entry(None), 120, ("--browserUrl=http://127.0.0.1:%d" % dbg,
                                                     "--no-usage-statistics", "--no-performance-crux"))
    negotiate(cl)
    out = {}
    try:
        from relay_app.browser import parse_pages
        pages, _ = parse_pages(_text(cl.request("tools/call", {"name": "list_pages", "arguments": {}})))
        for pid, url in pages:
            if re.search(r"/(c|chat)/conv-", url):
                fn = ("() => [...document.querySelectorAll('[data-search-result-target], [data-response-body], "
                      "[data-message-author-role]')].map((e) => [e.hasAttribute('data-response-body') || "
                      "e.getAttribute('data-message-author-role') === 'assistant' ? 'assistant' : 'user', "
                      "e.textContent.replace(/^You: /, '')])")
                res = cl.request("tools/call", {"name": "evaluate_script", "arguments": {"pageId": pid, "function": fn}})
                out[url.split("/", 3)[3]] = _json_of(_text(res))
    finally:
        cl.close()
    return out


def shots(c, mid, dbg, out):
    """Screenshots of the console (zh and en) with the MCP server's own new_page / take_screenshot
    tools (test tooling only)."""
    os.makedirs(out, exist_ok=True)
    from relay_app.browser import StdioClient, negotiate, find_entry
    cl = StdioClient("node", find_entry(None), 120, ("--browserUrl=http://127.0.0.1:%d" % dbg,
                                                     "--no-usage-statistics", "--no-performance-crux"))
    negotiate(cl)
    try:
        for lang in ("zh", "en"):
            for page, q in (("meeting", "?lang=%s&open=%s" % (lang, mid)), ("home", "?lang=%s&open=" % lang)):
                cl.request("tools/call", {"name": "new_page", "arguments": {"url": c.base + "/" + q}})
                lst = cl.request("tools/call", {"name": "list_pages", "arguments": {}})["content"][0]["text"]
                pid = int([x.split(":")[0] for x in lst.splitlines() if q in x][-1])
                cl.request("tools/call", {"name": "resize_page", "arguments": {"pageId": pid, "width": 1400, "height": 960}})
                time.sleep(4)
                res = cl.request("tools/call", {"name": "take_screenshot", "arguments": {"pageId": pid}})
                img = [x for x in res.get("content", []) if x.get("type") == "image"]
                if not img:
                    raise RuntimeError("screenshot failed: %s" % json.dumps(res)[:300])
                with open(os.path.join(out, "v2-%s-%s.png" % (page, lang)), "wb") as f:
                    f.write(base64.b64decode(img[0]["data"]))
    finally:
        cl.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    work = tempfile.mkdtemp(prefix="relay-e2e-")
    sport = free_port()
    threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", sport), Site).serve_forever, daemon=True).start()
    gpt, muse = "http://chatgpt.com.localtest:%d" % sport, "http://muse.ai.localtest:%d" % sport
    dbg = free_port()
    chrome = subprocess.Popen([args.chrome, "--headless=new", "--no-sandbox", "--no-first-run", "--no-proxy-server",
                               "--host-resolver-rules=MAP *.localtest 127.0.0.1",
                               "--remote-debugging-port=%d" % dbg, "--user-data-dir=" + os.path.join(work, "p"),
                               gpt + "/c/private"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    data = os.path.join(work, "data")
    os.makedirs(data)
    json.dump({"chatgpt": {"hosts": ["chatgpt.com.localtest"]}, "muse": {"hosts": ["muse.ai.localtest"]}},
              open(os.path.join(data, "platforms.json"), "w"))
    rep = {"environment": "real Chrome (headless test profile) + official chrome-devtools-mcp 1.15.0; "
                          "SYNTHETIC local chat pages, not real AI sites"}
    c = None
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen("http://127.0.0.1:%d/json/version" % dbg, timeout=2)
                break
            except OSError:
                time.sleep(0.2)
        os.environ["RELAY_FOCUS_AUDIT"] = "1"           # P0-03 diagnostics on
        c = Console(data)
        rep["post_without_token"] = c.post("/api/connect", {}, token=False).get("http")
        rep["start_before_connect"] = c.post("/api/meetings", {"goal": "x"}).get("code")
        rep["connect"] = c.post("/api/connect", {"mode": "http://127.0.0.1:%d" % dbg})
        a = c.post("/api/agents", {"platform": "chatgpt", "url": gpt + "/", "name": "ChatGPT"})["agent"]["id"]
        b = c.post("/api/agents", {"platform": "muse", "url": muse + "/", "name": "Muse"})["agent"]["id"]
        t0 = time.time()
        mid = c.post("/api/meetings", {"goal": "为新 App 制定第一个月的上线计划", "members": [a, b], "host": a,
                                       "budget": {"max_ai": 30, "chain": 30}})["id"]
        rep["start_s"] = round(time.time() - t0, 1)
        def both3(v):
            r = [x for x in v["chat"] if x["kind"] == "reply"]
            return all(sum(1 for x in r if x["from"] == s and x["to"].get(d) == "delivered") >= 3 for s, d in ((a, b), (b, a)))
        v = c.until(mid, both3, what=">= 3 forwards each way")
        replies = [x for x in v["chat"] if x["kind"] == "reply"]
        rep["forwards"] = {"ChatGPT->Muse": sum(1 for x in replies if x["from"] == a and x["to"].get(b) == "delivered"),
                           "Muse->ChatGPT": sum(1 for x in replies if x["from"] == b and x["to"].get(a) == "delivered")}
        # human broadcast while the AIs keep talking, then @Muse only
        # a delivery the page shows only after the 3 s confirmation window: verified automatically
        c.app.browser.send_confirm_s = 3
        c.app.meetings.verify_every_s = 1
        n0 = c.post("/api/meetings/%s/say" % mid, {"text": "（慢速渲染测试）请简短回应"})["no"]
        v = c.until(mid, lambda v: all(s == "delivered" for x in v["chat"] if x["no"] == n0 for s in x["to"].values()),
                    what="slow delivery verified")
        recs = [json.loads(x) for x in open(os.path.join(data, "orchestrator", "state", "discussion.jsonl"), encoding="utf-8")]
        rec = [r for r in recs if r.get("kind") == "send_reconciled"]
        rep["slow_delivery"] = {"to": next(x["to"] for x in v["chat"] if x["no"] == n0),
                                "reconciled": [(r["status"], r["reason"]) for r in rec],
                                "user_asked": any(e["text"] == "uncertain" for e in v["notices"]),
                                "delivery_log": [(e["phase"], e["evidence"] if isinstance(e["evidence"], str) else
                                                  e["evidence"].get("match")) for e in
                                                 c.get("/api/diagnostics")["delivery_log"] if e["phase"] != "confirmed"]}
        c.app.browser.send_confirm_s = 20
        n1 = c.post("/api/meetings/%s/say" % mid, {"text": "所有人：请把预算控制在 5000 元以内"})["no"]
        n2 = c.post("/api/meetings/%s/say" % mid, {"text": "@Muse 请评估最大的风险"})["no"]
        v = c.until(mid, lambda v: all(s == "delivered" for x in v["chat"] if x["no"] in (n1, n2) for s in x["to"].values()),
                    what="human messages delivered")
        rep["human_broadcast_to"] = next(x["to"] for x in v["chat"] if x["no"] == n1)
        rep["human_mention_to"] = next(x["to"] for x in v["chat"] if x["no"] == n2)
        # one upload in the public chat reaches both AIs, each with its own status
        req = urllib.request.Request(c.base + "/api/meetings/%s/upload" % mid, b"Budget plan v1\n", method="POST",
                                     headers={"X-Relay-Token": c.app.token, "X-File-Name": urllib.request.quote("预算.txt")})
        f = json.load(urllib.request.urlopen(req, timeout=30))
        n4 = c.post("/api/meetings/%s/say" % mid, {"text": "请阅读附件中的预算", "files": [f["id"]]})["no"]
        v = c.until(mid, lambda v: all(s in ("sent", "sent_unverified", "failed", "unsupported") for x in v["chat"] if x["no"] == n4
                                       for s in x["fstat"].values() for s in s.values()), what="attachment")
        rep["attachment_status"] = {v["m"]["people"][k]["name"]: s for k, s in next(x for x in v["chat"] if x["no"] == n4)["fstat"].items()}
        v = c.until(mid, lambda v: sum(1 for x in v["chat"] if x["kind"] == "reply" and "我收到了附件" in x["text"]) >= 2,
                    what="replies mention the attachment")
        rep["ais_saw_attachment"] = sorted({v["m"]["people"][x["from"]]["name"] for x in v["chat"]
                                            if x["kind"] == "reply" and "收到了附件：预算.txt" in x["text"]})   # the real file name
        # pause: nothing new is submitted; a reply being generated is still recorded
        c.post("/api/meetings/%s/pause" % mid)
        time.sleep(1)
        sends_at_pause = sum(1 for t, _ in c.app.browser.calls if t == "press_key")
        time.sleep(8)
        v = c.get("/api/meetings/" + mid)
        rep["pause"] = {"status": v["m"]["status"], "new_submits_while_paused":
                        sum(1 for t, _ in c.app.browser.calls if t == "press_key") - sends_at_pause,
                        "states": {v["m"]["people"][k]["name"]: s["state"] for k, s in v["agents"].items()}}
        c.post("/api/meetings/%s/resume" % mid)
        n_ai = v["m"]["ai_count"]
        c.until(mid, lambda v: v["m"]["ai_count"] >= n_ai + 2, what="after resume")
        # host change, then the human asks for the final plan; the new host ends the meeting
        c.post("/api/meetings/%s/host" % mid, {"agent": b})
        c.post("/api/meetings/%s/request" % mid, {"what": "final"})
        v = c.until(mid, lambda v: v["m"]["status"] == "ended", what="final")
        rep["host_now"] = v["m"]["people"][v["m"]["host"]]["name"]
        rep["artifacts"] = [(x["kind"], x["version"], x["by_name"], x["approved"]) for x in v["artifacts"]]
        c.until(mid, lambda v: all(s["state"] in ("idle", "error") for s in v["agents"].values()), timeout=60,
                what="all idle")
        v = c.get("/api/meetings/" + mid)
        rep["latency"] = v["latency"]
        recs = [json.loads(x) for x in open(os.path.join(data, "orchestrator", "state", "discussion.jsonl"), encoding="utf-8")]
        mrecs = [r for r in recs if r.get("project_id") == mid]
        sent = [r for r in mrecs if r.get("kind") == "message" and r.get("status") == "sent"]
        rep["duplicate_deliveries"] = len(sent) - len({r["content"] for r in sent})
        pairs = [(r["recipient"], n) for r in sent for n in r["items"]]
        rep["items_delivered_twice"] = sorted({p for p in pairs if pairs.count(p) > 1})
        # the chat equals the real pages: every AI reply on a page is in the meeting, same text, same order
        pages = page_turns(dbg)
        st = c.get("/api/state")
        binds = {k: u.split(":%d" % sport)[1] for k, u in json.load(open(os.path.join(data, "meetings", mid + ".json")))["bindings"].items()}
        rep["bindings_followed"] = binds
        match = {}
        for aid in (a, b):
            path = binds[aid].lstrip("/")
            page_replies = [x[1] for x in pages.get(path, []) if x[0] == "assistant"]
            chat_replies = [x["text"] for x in v["chat"] if x["from"] == aid]
            page_users = [x[1] for x in pages.get(path, []) if x[0] == "user"]
            match[v["m"]["people"][aid]["name"]] = {"page_replies": len(page_replies), "chat_replies": len(chat_replies),
                                                   "equal": page_replies == chat_replies,
                                                   "page_user_turns": len(page_users),
                                                   "ledger_sends": sum(1 for r in sent if r["recipient"] == aid)}
        rep["chat_matches_pages"] = match
        ledger = open(os.path.join(data, "orchestrator", "state", "discussion.jsonl"), encoding="utf-8").read()
        rep["privacy_markers_in_ledger"] = [m for m in ("PRIVATE-OTHER-CHAT-CONTENT", "PRIVATE-SIDEBAR", "PRIVATE-TAB-TITLE")
                                            if m in ledger]
        rep["mcp_tools_used"] = sorted({t for t, _ in c.app.browser.calls})
        rep["model_read"] = {v["m"]["people"][k]["name"]: w for k, w in v["m"]["warnings"].items()}
        fl = c.get("/api/diagnostics")["focus_log"]
        rep["focus_audit"] = {"entries": len(fl), "became_visible_after": sorted({e["tool"] for e in fl if e.get("to") == "visible"
                                                                                  and e.get("from") != "visible"}),
                              "new_tabs": [e.get("to") for e in fl if e["tool"] == "new_page"]}
        rep["discover"] = {c.app.registry.all()[k]["name"]: v for k, v in c.get("/api/tabs")["profiles"].items()}
        rep["search"] = len(c.get("/api/search?q=" + urllib.request.quote("试点"))["results"]) > 0
        if args.out:
            shots(c, mid, dbg, args.out)
            os.makedirs(args.out, exist_ok=True)
            with open(os.path.join(args.out, "meeting.md"), "wb") as f:
                f.write(urllib.request.urlopen(c.base + "/api/meetings/%s/export.md" % mid).read())
        # restart: config and records survive; continuing reopens the meeting's own chats
        c.close()
        c = Console(data)
        c.post("/api/connect", {"mode": "http://127.0.0.1:%d" % dbg})
        v2 = c.get("/api/meetings/" + mid)
        rep["after_restart"] = {"status": v2["m"]["status"], "messages": len(v2["chat"]), "artifacts": len(v2["artifacts"]),
                                "profiles": len(c.get("/api/state")["agents"])}
        n3 = c.post("/api/meetings/%s/say" % mid, {"text": "我们继续：请补充推广渠道"})["no"]
        v3 = c.until(mid, lambda v: all(s == "delivered" for x in v["chat"] if x["no"] == n3 for s in x["to"].values()),
                     what="continue after restart")
        rep["continued_same_chats"] = {v3["m"]["people"][k]["name"]: s["session"].get("state") for k, s in v3["agents"].items()}
        c.post("/api/meetings/%s/end" % mid)
        c.until(mid, lambda v: all(s["state"] in ("idle", "error") for s in v["agents"].values()), timeout=60)
        rep["disconnect"] = c.post("/api/disconnect")
    finally:
        if c:
            c.close()
        chrome.terminate()
        chrome.wait(10)
    print(json.dumps(rep, indent=2, ensure_ascii=False))
    if args.out:
        json.dump(rep, open(os.path.join(args.out, "e2e-report.json"), "w"), indent=2, ensure_ascii=False)
        shutil.copy(os.path.join(data, "orchestrator", "state", "discussion.jsonl"), os.path.join(args.out, "ledger.jsonl"))
    ok = min(rep["forwards"].values()) >= 3 and rep["artifacts"] and rep["artifacts"][0][0] == "final" \
        and not rep["privacy_markers_in_ledger"] and rep["duplicate_deliveries"] == 0 \
        and all(x["equal"] and x["page_user_turns"] == x["ledger_sends"] for x in rep["chat_matches_pages"].values()) \
        and rep["pause"]["new_submits_while_paused"] == 0 and not rep["slow_delivery"]["user_asked"]
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
