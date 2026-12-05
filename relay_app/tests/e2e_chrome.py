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
<form id="f"><textarea id="prompt-textarea"></textarea></form>
<script>
const NAME = %(name)r, t = document.getElementById('t'), box = document.getElementById('prompt-textarea');
function turn(role, text) { const d = document.createElement('div'); d.setAttribute('data-message-author-role', role);
  d.textContent = text; t.appendChild(d); return d; }
function answer(p) {
  const m = p.match(/\\| round (\\d+) /), r = m ? +m[1] : 0;
  const full = p.includes('Write the final integrated solution')
    ? '## Recommended solution\\nShip a small pilot first (' + NAME + ').\\n## Rationale\\nLowest risk.\\n## Main alternatives\\nBig-bang launch.\\n## Risks and limitations\\nPilot scope too small.\\n## Unresolved disagreements\\nTimeline.\\n## Next steps\\nPick pilot users.'
    : NAME + ' position for round ' + r + ': ' + (r > 1 ? 'revised after reading the others.' : 'initial proposal.') +
      '\\nAGREED: start with a pilot\\nDISAGREE: timeline\\nSTATUS: ' + (r >= 2 ? 'CONVERGED' : 'CONTINUE');
  const stop = document.createElement('button'); stop.setAttribute('data-testid', 'stop-button'); stop.textContent = 'Stop';
  document.getElementById('f').appendChild(stop);
  const out = turn('assistant', ''); const w = full.split(' '); let i = 0;
  const iv = setInterval(() => { i++; out.textContent = w.slice(0, i).join(' '); if (i >= w.length) { clearInterval(iv); stop.remove(); } }, 1500 / w.length);
}
box.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault();
  const v = box.value.trim(); if (!v) return; box.value = ''; turn('user', v); setTimeout(() => answer(v), 300); } });
</script></body></html>"""

CHATS = {"/c/agent-a": "Synthetic A", "/c/agent-c": "Synthetic C", "/chat/agent-b": "Synthetic B"}


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/c/private":
            page = PAGE % dict(title="PRIVATE-TAB-TITLE", name="x",
                               seed='<div data-message-author-role="user">PRIVATE-OTHER-CHAT-CONTENT-DO-NOT-READ</div>')
        elif self.path in CHATS:
            page = PAGE % dict(title="chat", name=CHATS[self.path], seed="")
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
    urls = [gpt + "/c/agent-a", gpt + "/c/agent-c", muse + "/chat/agent-b", gpt + "/c/private"]
    dbg = free_port()
    chrome = subprocess.Popen([args.chrome, "--headless=new", "--no-sandbox", "--no-first-run", "--no-proxy-server",
                               "--host-resolver-rules=MAP *.localtest 127.0.0.1",
                               "--remote-debugging-port=%d" % dbg, "--user-data-dir=" + os.path.join(work, "p"), urls[0]],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    data = os.path.join(work, "data")
    os.makedirs(data)
    json.dump({"chatgpt": {"hosts": ["chatgpt.com.localtest"]}, "muse": {"hosts": ["muse.ai.localtest"]}},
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
        names = {"/c/agent-a": "ChatGPT A", "/c/agent-c": "ChatGPT C", "/chat/agent-b": "Muse B"}
        ids = {}
        for t in tabs:
            path = "/" + t["url"].split("/", 3)[3]
            if path in names:
                ids[path] = c.post("/api/agents", {"url": t["url"], "platform": t["platform"], "name": names[path],
                                                   "role": "critic" if "b" in path else ""})["agent"]["id"]
        rep["agents_added"] = len(ids)
        a, b, cc = ids["/c/agent-a"], ids["/chat/agent-b"], ids["/c/agent-c"]
        # 1. two agents (ChatGPT + Muse), collaborate
        did = c.post("/api/discussions", {"question": "How should a small team launch a new app?",
                                          "goal": "a plan for the first month", "agents": [a, b], "max_rounds": 3,
                                          "mode": "collaborate"})["id"]
        v = c.wait(did)
        rep["two_agents"] = summary(c, did, v)
        # 2. three agents, debate, two chats of the same platform; add a requirement while running
        did3 = c.post("/api/discussions", {"question": "Build or buy a CRM?", "agents": [a, b, cc], "mode": "debate",
                                           "max_rounds": 2})["id"]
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


def summary(c, did, v):
    import collections
    sends = collections.Counter()
    for r in v["rounds"]:
        for e in r["entries"]:
            if e["sent"]:
                sends[(r["n"], e["agent"])] += 1
    return {"status": v["d"]["status"], "rounds": len(v["rounds"]), "final_has_sections": bool(v["final"]) and
            all(h in v["final"] for h in ("## Recommended solution", "## Risks and limitations", "## Next steps")),
            "agreed": v["agreed"], "disagree": v["disagree"], "dropped": v["d"]["dropped"],
            "blockers": v["blockers"], "duplicate_sends": [k for k, n in sends.items() if n > 1],
            "replies": sum(1 for r in v["rounds"] for e in r["entries"] if e["reply"]),
            "events": [e["text"] for e in v["d"]["events"]][-6:]}


if __name__ == "__main__":
    sys.exit(main())
