#!/usr/bin/env python3
"""Runs the PoC end to end without any real account: local synthetic ChatGPT/Muse chats,
a real Chrome (test profile, loopback debugging port), the real official MCP server
(1.15.0) and the unchanged Candidate 8 orchestrator. Then three robustness scenarios:
page reload, MCP disconnect/reconnect, chat switch (URL no longer the authorized one),
plus a crash after consumption (recovery gate).

    python poc_synthetic.py --chrome <chrome> --entry <chrome-devtools-mcp.js> --out <dir>
"""
import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
import synthetic_sites  # noqa: E402
import relay  # noqa: E402
from mcp_transport import McpTransport, TransportRefused  # noqa: E402


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def start_chrome(chrome, urls, profile):
    port = free_port()
    # The test hosts chatgpt.com.localtest / muse.ai.localtest resolve to the local server, so the
    # page origins carry the site names the unchanged Adapter derives the sender from.
    proc = subprocess.Popen([chrome, "--headless=new", "--no-sandbox", "--no-first-run",
                             "--host-resolver-rules=MAP *.localtest 127.0.0.1",
                             "--no-proxy-server",
                             "--remote-debugging-address=127.0.0.1", "--remote-debugging-port=%d" % port,
                             "--user-data-dir=" + profile, urls[0]],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:
            urllib.request.urlopen("http://127.0.0.1:%d/json/version" % port, timeout=2)
            break
        except OSError:
            time.sleep(0.2)
    else:
        raise RuntimeError("chrome did not start")
    for url in urls[1:]:            # the user's other tabs (test harness, not the transport)
        req = urllib.request.Request("http://127.0.0.1:%d/json/new?%s" % (port, url), method="PUT")
        urllib.request.urlopen(req, timeout=10)
    time.sleep(2)
    return proc, port


def skill_copy(dest):
    for d in ("orchestrator", "transport", "approvals"):
        shutil.copytree(os.path.join(REPO, d), os.path.join(dest, d),
                        ignore=shutil.ignore_patterns("__pycache__", "state", "*.exe", "extension", "native_host"))
    return dest


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome", required=True)
    ap.add_argument("--entry", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    port = free_port()
    synthetic_sites.serve(port)
    gpt, muse = "http://chatgpt.com.localtest:%d" % port, "http://muse.ai.localtest:%d" % port
    chats = {"chatgpt": gpt + "/chatgpt/c/test-chat-1", "muse": muse + "/muse/chat/test-chat-2"}
    private = gpt + "/chatgpt/c/private-other-chat"
    origins = {"chatgpt": gpt, "muse": muse}
    work = tempfile.mkdtemp(prefix="oss-poc-")
    chats_file = os.path.join(work, "chats.json")
    json.dump(chats, open(chats_file, "w"))
    proc, dbg = start_chrome(args.chrome, [chats["chatgpt"], chats["muse"], private], os.path.join(work, "profile"))
    report = {"mcp": "chrome-devtools-mcp 1.15.0 (official, pinned)", "browser": "real Chrome, test profile",
              "sites": "synthetic local chats (no real account)"}
    try:
        # 1. three-round relay through the unchanged orchestrator
        skill = skill_copy(os.path.join(work, "skill"))
        common = ["--skill-root", skill, "--chats", chats_file, "--connect", "http://127.0.0.1:%d" % dbg,
                  "--entry", args.entry, "--synthetic-origins"]
        code = relay.main(common + ["--rounds", "3", "--evidence", os.path.join(args.out, "relay-3-rounds.json")])
        report["relay_3_rounds"] = json.load(open(os.path.join(args.out, "relay-3-rounds.json")))
        report["relay_3_rounds"]["exit"] = code
        led = open(os.path.join(skill, "orchestrator", "state", "discussion.jsonl"), encoding="utf-8").read()
        recs = [json.loads(l) for l in led.splitlines() if l.strip()]
        sys.path.insert(0, os.path.join(skill, "orchestrator"))
        import file_log
        report["relay_transcript"] = [(m["turn_number"], m["status"], m.get("sender"), m["content"])
                                      for m in file_log.project_view(recs, "P-MCP-RELAY")["effective"]]
        report["privacy"] = {m: (m in led) for m in ("PRIVATE-OTHER-CHAT-CONTENT-DO-NOT-READ",
                                                     "PRIVATE-SIDEBAR-TITLE-DO-NOT-READ", "PRIVATE-TAB-TITLE")}
        # 2. scenarios on a fresh project
        run = relay.load_runner(skill)
        run.MAX_ROUNDS = 20
        import adapter as adapter_mod
        adapter_mod.SITE_ORIGINS.update(origins)
        report["scenarios"] = scenarios(run, skill, chats, dbg, args.entry, work)
    finally:
        proc.terminate()
        proc.wait(10)
    json.dump(report, open(os.path.join(args.out, "poc-report.json"), "w"), indent=2)
    print(json.dumps({k: v for k, v in report.items() if k != "relay_3_rounds"}, indent=2))
    print("relay:", {k: v for k, v in report["relay_3_rounds"].items() if k != "steps"})


def attach(run, skill, chats, dbg, entry):
    r = run.Runner(skill, mode="native_host")
    t = McpTransport.start("node", entry, ("browserUrl", "http://127.0.0.1:%d" % dbg), chats, r.log_path, run.file_log)
    r.adapter.native_host_connected = lambda: True
    r.adapter._write_command, r.adapter._wait_outbox = t.write, t.wait
    return r, t


def scenarios(run, skill, chats, dbg, entry, work):
    out = {}
    pid = "P-SCEN"
    r, t = attach(run, skill, chats, dbg, entry)
    rl = relay.Relay(run, r, t, pid, [])
    relay.call(r.create, "scenarios", pid)
    # reload during a reply: the page loses its DOM (synthetic chat restarts empty); the read must
    # not invent a reply, and must not bind to an unrelated last user turn
    rl.send("chatgpt", "RC15-SCEN reload test", work)
    t.client.request("tools/call", {"name": "evaluate_script", "arguments": {
        "pageId": t.page_id("chatgpt"), "function": "() => { location.reload(); return true; }"}})
    time.sleep(2)
    code, res = relay.call(r.advance, pid, site="chatgpt")
    out["reload_mid_reply"] = {"code": code, "status": res.get("status") or res.get("error"),
                               "content_returned": "content" in res}
    # MCP disconnect / reconnect: kill the MCP server, start a new one, continue the same project
    t.client.proc.kill()
    r2, t2 = attach(run, skill, chats, dbg, entry)
    rl2 = relay.Relay(run, r2, t2, pid, [])
    code, res = relay.call(r2.resume, pid)
    rl2.send("chatgpt", "RC15-SCEN after reconnect", work)
    content = rl2.read("chatgpt")
    out["mcp_reconnect"] = {"resumed_or_active": code in (0, 1), "reply_after_reconnect": bool(content),
                            "turn": r2._turn_number(pid)}
    # chat switch: the authorized tab navigates to another chat -> refused, nothing sent
    pid_tab = t2.page_id("muse")
    t2.client.request("tools/call", {"name": "evaluate_script", "arguments": {
        "pageId": pid_tab, "function": "() => { history.pushState({}, '', '/muse/chat/another-chat'); return true; }"}})
    intents_before = sum(1 for x in run.file_log.read_records(r2.log_path) if x.get("kind") == "send_intent")
    try:
        rl2.send("muse", "RC15-SCEN must not be sent", work)
        out["chat_switch"] = {"refused": False}
    except RuntimeError as error:
        out["chat_switch"] = {"refused": True, "reason": str(error)[:120]}
    out["chat_switch"]["send_intents_added"] = sum(
        1 for x in run.file_log.read_records(r2.log_path) if x.get("kind") == "send_intent") - intents_before
    t2.client.request("tools/call", {"name": "evaluate_script", "arguments": {
        "pageId": pid_tab, "function": "() => { history.pushState({}, '', '/muse/chat/test-chat-2'); return true; }"}})
    # crash after consumption: consume through the adapter only (no message recorded) -> gate
    rl2.send("muse", "RC15-SCEN consume without recording", work)
    time.sleep(3)
    r2.adapter.read_latest("muse", pid)
    codes = [relay.call(r2.advance, pid, site=s, **kw)[1].get("status")
             for s, kw in (("muse", {}), ("chatgpt", {"reply_file": os.path.join(work, "out.txt")}))]
    view = run.file_log.project_view(run.file_log.read_records(r2.log_path), pid)
    seq = view["next_recoverable"]
    rec = relay.call(r2.recover, pid, seq)[1].get("status")
    res = relay.call(r2.resume, pid)[1].get("status")
    out["recovery_gate"] = {"after_unrecorded_consumption": codes, "recover": rec, "resume": res}
    out["verify_ok"] = run.file_log.verify_log(r2.log_path)["ok"]
    out["mcp_tools_used"] = sorted({c[0] for c in t.calls + t2.calls})
    t2.close()
    return out


if __name__ == "__main__":
    main()
