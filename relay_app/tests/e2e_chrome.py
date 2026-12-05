#!/usr/bin/env python3
"""End-to-end product test through the console's HTTP API, with a REAL Chrome and the REAL
official chrome-devtools-mcp 1.15.0, against SYNTHETIC local chat pages (no real AI site,
no account). Hosts chatgpt.com.localtest / muse.ai.localtest map to a local server.

    python relay_app/tests/e2e_chrome.py --chrome <chrome binary> [--out <dir>]
"""
import argparse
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
<style>[data-message-author-role]{white-space:pre-wrap}</style></head><body>
<nav>PRIVATE-SIDEBAR-TITLE-DO-NOT-READ</nav><main id="t">%(seed)s</main>
<button data-testid="model-switcher-dropdown-button" aria-label="Model: %(model)s">%(model)s</button>
<form id="f"><textarea id="prompt-textarea"></textarea></form>
<script>
const NAME = %(name)r, t = document.getElementById('t'), box = document.getElementById('prompt-textarea');
function turn(role, text) { const d = document.createElement('div'); d.setAttribute('data-message-author-role', role);
  d.textContent = text; t.appendChild(d); return d; }
function answer(p) {
  const m = p.match(/(?:第(\\d+)轮|Round (\\d+))/), r = m ? +(m[1] || m[2]) : 0;
  const ask = (NAME === 'Synthetic A' && r === 1) ? '\\n@Muse B：请从工程角度评估这个方案的主要风险。' : '';
  const full = (p.includes('[Type] Final synthesis') || p.includes('【消息类型】最终综合'))
    ? '## Recommended solution\\nShip a small pilot first (' + NAME + ').\\n## Rationale\\nLowest risk.\\n## Main alternatives\\nBig-bang launch.\\n## Risks and limitations\\nPilot scope too small.\\n## Unresolved disagreements\\nTimeline.\\n## Next steps\\nPick pilot users.'
    : NAME + ' position for round ' + r + ': ' + (r > 1 ? 'revised after reading the others.' : 'initial proposal.') +
      ask + '\\nAGREED: start with a pilot\\nDISAGREE: timeline\\nSTATUS: ' + (r >= 2 ? 'CONVERGED' : 'CONTINUE');
  const stop = document.createElement('button'); stop.setAttribute('data-testid', 'stop-button'); stop.textContent = 'Stop';
  document.getElementById('f').appendChild(stop);
  const out = turn('assistant', ''); const w = full.split(' '); let i = 0;
  const iv = setInterval(() => { i++; out.textContent = w.slice(0, i).join(' '); if (i >= w.length) { clearInterval(iv); stop.remove(); } }, 1500 / w.length);
}
box.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault();
  const v = box.value.trim(); if (!v) return; box.value = ''; turn('user', v);
  // like ChatGPT: a new chat at "/" gets its conversation URL after the first message
  if (location.pathname === '/') setTimeout(() => history.pushState({}, '', '/c/conv-' + Math.random().toString(36).slice(2, 8)), 150);
  setTimeout(() => answer(v), 300); } });
</script></body></html>"""

CHATS = {"/": "Synthetic A", "/c/agent-c": "Synthetic C", "/chat/agent-b": "Synthetic B"}


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/c/private":
            page = PAGE % dict(title="PRIVATE-TAB-TITLE", name="x", model="Instant",
                               seed='<div data-message-author-role="user">PRIVATE-OTHER-CHAT-CONTENT-DO-NOT-READ</div>')
        elif self.path in CHATS:
            page = PAGE % dict(title="chat", name=CHATS[self.path], seed="",
                               model="GPT Thinking" if self.path == "/c/agent-c" else "GPT Instant")
        else:
            self.send_response(404)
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
            return json.load(urllib.request.urlopen(req, timeout=120))
        except urllib.error.HTTPError as e:
            return {"http": e.code, **json.load(e)}

    def start(self, body, log):
        """Like the console: a model / banner warning is shown first; the user confirms."""
        r = self.post("/api/discussions", body)
        if r.get("needs_confirm"):
            log.append({c["name"]: (c["problem"], c.get("model")) for c in r["needs_confirm"].values()})
            r = self.post("/api/discussions", dict(body, confirmed=True))
        return r["id"]

    def wait(self, did, states=("completed", "failed", "blocked", "stopped", "paused"), timeout=240):
        end = time.time() + timeout
        while time.time() < end:
            v = self.get("/api/discussions/" + did)
            if v["d"]["status"] in states:
                return v
            time.sleep(1)
        raise RuntimeError("timeout: %s %s" % (v["d"]["status"], [e["text"] for e in v["d"]["events"]][-5:]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    work = tempfile.mkdtemp(prefix="relay-e2e-")
    sport = free_port()
    threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", sport), Site).serve_forever, daemon=True).start()
    gpt, muse = "http://chatgpt.com.localtest:%d" % sport, "http://muse.ai.localtest:%d" % sport
    urls = [gpt + "/", gpt + "/c/agent-c", muse + "/chat/agent-b", gpt + "/c/private"]
    dbg = free_port()
    chrome = subprocess.Popen([args.chrome, "--headless=new", "--no-sandbox", "--no-first-run", "--no-proxy-server",
                               "--host-resolver-rules=MAP *.localtest 127.0.0.1",
                               "--remote-debugging-port=%d" % dbg, "--user-data-dir=" + os.path.join(work, "p"), urls[0]],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    data = os.path.join(work, "data")
    os.makedirs(data)
    json.dump({"chatgpt": {"hosts": ["chatgpt.com.localtest"]}, "muse": {"hosts": ["muse.ai.localtest"],
                                                                          "chat": [r"^/chat/[\w-]+"]}},
              open(os.path.join(data, "platforms.json"), "w"))
    rep = {"environment": "real Chrome (headless test profile) + official chrome-devtools-mcp 1.15.0; "
                          "SYNTHETIC local chat pages, not real AI sites"}
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen("http://127.0.0.1:%d/json/version" % dbg, timeout=2)
                break
            except OSError:
                time.sleep(0.2)
        for u in urls[1:]:
            urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d/json/new?%s" % (dbg, u), method="PUT"))
        time.sleep(2)
        c = Console(data)
        rep["post_without_token"] = c.post("/api/connect", {}, token=False).get("http")
        rep["start_before_connect"] = c.post("/api/discussions", {"question": "x"}).get("error")
        rep["connect"] = c.post("/api/connect", {"mode": "http://127.0.0.1:%d" % dbg})
        tabs = c.get("/api/tabs")["tabs"]
        rep["bindable_tabs"] = len(tabs)
        names = {"/": ("ChatGPT A", "总指挥"), "/c/agent-c": ("ChatGPT C", "独立审核"), "/chat/agent-b": ("Muse B", "技术专家")}
        ids = {}
        for t in tabs:
            path = "/" + t["url"].split("/", 3)[3]
            if path in names:
                ids[path] = c.post("/api/agents", {"url": t["url"], "platform": t["platform"], "page": t["page"],
                                                   "name": names[path][0], "role": names[path][1]})["agent"]["id"]
        rep["agents_added"] = len(ids)
        a, b, cc = ids["/"], ids["/chat/agent-b"], ids["/c/agent-c"]
        rep["agent_a_bound_to_new_chat"] = next(x["url"] for x in c.get("/api/state")["agents"] if x["id"] == a).endswith(":%d/" % sport)
        # 1. two agents (ChatGPT + Muse), collaborate
        rep["precheck"] = []
        did = c.start({"question": "小团队应该如何推出一款新 App？", "goal": "第一个月的行动计划", "agents": [a, b],
                       "max_rounds": 3, "mode": "collaborate"}, rep["precheck"])
        v = c.wait(did)
        rep["two_agents"] = summary(c, did, v)
        st = c.get("/api/state")
        rep["new_chat_url_followed"] = {"agent_a_url_now": next(x["url"] for x in st["agents"] if x["id"] == a).split(":%d" % sport)[1],
                                        "events": [{k: e[k] for k in ("event", "from", "to")} for e in st["browser_events"]]}
        rep["directed_round"] = [(e["from"], e["to"], e["round"], e.get("type")) for e in v["stream"]
                                 if e["from"] != "relay" and e["round"] == 2]
        sent_b2 = [e["text"] for e in v["stream"] if e["from"] == "relay" and e["to"] == [b] and e["round"] == 2]
        rep["chat_shows_identity"] = bool(sent_b2) and all(x in sent_b2[0] for x in (
            "【发送者】Agent Relay 调度器（转达 ChatGPT A 的提问）", "【接收者】@Muse B（技术专家）", "【消息类型】定向提问",
            "【ChatGPT A（总指挥） 向你提问】请从工程角度评估这个方案的主要风险。"))
        # 2. three agents, debate, two chats of the same platform; add a requirement while running
        did3 = c.start({"question": "Build or buy a CRM?", "agents": [a, b, cc], "mode": "debate", "max_rounds": 2},
                       rep["precheck"])
        time.sleep(2)
        c.post("/api/discussions/%s/require" % did3, {"text": "Assume a budget of 5,000 EUR."})
        c.post("/api/discussions/%s/pause" % did3)
        p = c.wait(did3, ("paused",))
        rep["three_agents_pause"] = p["d"]["status"]
        c.post("/api/discussions/%s/resume" % did3)
        v3 = c.wait(did3)
        rep["three_agents_debate"] = summary(c, did3, v3)
        ledger = open(os.path.join(data, "orchestrator", "state", "discussion.jsonl"), encoding="utf-8").read()
        recs = [json.loads(line) for line in ledger.splitlines()]
        rep["requirement_delivered"] = any("5,000 EUR" in (r.get("content") or "") for r in recs
                                           if r.get("kind") == "message" and r.get("status") == "sent")
        rep["privacy_markers_in_ledger"] = [m for m in ("PRIVATE-OTHER-CHAT-CONTENT", "PRIVATE-SIDEBAR", "PRIVATE-TAB-TITLE")
                                            if m in ledger]
        rep["mcp_tools_used"] = sorted({t for t, _ in c.app.browser.calls})
        if args.out:
            shots(c, did, dbg, args.out)
        rep["disconnect"] = c.post("/api/disconnect")
        rep["connected_after_disconnect"] = c.get("/api/state")["browser"]["connected"]
    finally:
        chrome.terminate()
        chrome.wait(10)
    print(json.dumps(rep, indent=2, ensure_ascii=False))
    if args.out:
        os.makedirs(args.out, exist_ok=True)
        json.dump(rep, open(os.path.join(args.out, "e2e-report.json"), "w"), indent=2, ensure_ascii=False)
        shutil.copy(os.path.join(data, "orchestrator", "state", "discussion.jsonl"), os.path.join(args.out, "ledger.jsonl"))
        with open(os.path.join(args.out, "two-agents.md"), "wb") as f:
            f.write(urllib.request.urlopen(c.base + "/api/discussions/%s/export.md" % did).read())
    ok = rep["two_agents"]["status"] == "completed" and rep["three_agents_debate"]["status"] == "completed" \
        and not rep["privacy_markers_in_ledger"]
    return 0 if ok else 1


def shots(c, did, dbg, out):
    """Screenshots of the console (zh and en), taken in the test Chrome with the MCP server's own
    new_page / take_screenshot tools (test tooling only; the product never uses these tools)."""
    os.makedirs(out, exist_ok=True)
    from relay_app.browser import StdioClient, negotiate, find_entry
    cl = StdioClient("node", find_entry(None), 120, ("--browserUrl=http://127.0.0.1:%d" % dbg,
                                                     "--no-usage-statistics", "--no-performance-crux"))
    negotiate(cl)
    try:
        for lang in ("zh", "en"):
            for page, q in (("discussion", "?lang=%s&open=%s" % (lang, did)), ("home", "?lang=%s&open=" % lang)):
                r = cl.request("tools/call", {"name": "new_page", "arguments": {"url": c.base + "/" + q}})
                pid = int(re.findall(r"^(\d+): .*%s" % re.escape(q.replace("?", "\\?")), "\n".join(
                    x.get("text", "") for x in r["content"]), re.M)[-1]) if False else None
                lst = cl.request("tools/call", {"name": "list_pages", "arguments": {}})["content"][0]["text"]
                pid = int([l.split(":")[0] for l in lst.splitlines() if q in l][-1])
                cl.request("tools/call", {"name": "resize_page", "arguments": {"pageId": pid, "width": 1320,
                                                                              "height": 1000}})
                time.sleep(4)
                res = cl.request("tools/call", {"name": "take_screenshot", "arguments": {"pageId": pid, "fullPage": True}})
                img = [x for x in res.get("content", []) if x.get("type") == "image"]
                if not img:
                    raise RuntimeError("screenshot failed: %s" % json.dumps(res)[:300])
                import base64
                with open(os.path.join(out, "console-%s-%s.png" % (page, lang)), "wb") as f:
                    f.write(base64.b64decode(img[0]["data"]))
    finally:
        cl.close()


def summary(c, did, v):
    import collections
    sends = collections.Counter((e["round"], tuple(e["to"])) for e in v["stream"] if e["from"] == "relay")
    return {"status": v["d"]["status"], "rounds": v["d"]["round"], "final_has_sections": bool(v["final"]) and
            all(h in v["final"] for h in ("## Recommended solution", "## Risks and limitations", "## Next steps")),
            "agent_status": {v["d"]["names"][a]: x["state"] for a, x in v["agent_status"].items()},
            "agreed": v["agreed"], "disagree": v["disagree"], "dropped": v["d"]["dropped"],
            "blockers": v["blockers"], "duplicate_sends": [k for k, n in sends.items() if n > 1],
            "replies": sum(1 for e in v["stream"] if e["type"] == "reply"),
            "events": [e["text"] for e in v["d"]["events"]][-6:]}


if __name__ == "__main__":
    sys.exit(main())
