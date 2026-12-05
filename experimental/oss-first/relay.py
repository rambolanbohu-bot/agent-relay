#!/usr/bin/env python3
"""ChatGPT <-> Muse relay over the official Chrome DevTools MCP, driving the UNCHANGED
Candidate 8 orchestrator (orchestrator/run.py Runner) and Adapter.

Each round: ChatGPT's latest reply (a task) is sent to Muse; Muse's reply is sent back to
ChatGPT; ChatGPT's reply is the next task. Round 0 sends the seed text to ChatGPT.

Real browser (user's daily Chrome, explicit consent):
  1. Chrome 144+: open chrome://inspect/#remote-debugging and turn on remote debugging.
  2. Create two NEW, non-sensitive test chats; put their exact URLs in a config file:
     {"chatgpt": "https://chatgpt.com/c/<id>", "muse": "https://muse.ai/<path>"}
  3. python relay.py --skill-root <Candidate 8 install or repo> --chats chats.json --connect autoConnect
     and click "Allow" in Chrome's remote-debugging dialog.
Test browser: --connect http://127.0.0.1:<port> (--browserUrl).

Nothing is sent to any page but the two configured chats. Every step is in the Candidate 8
ledger (orchestrator/state/discussion.jsonl); a crash leaves the project behind the
project-wide recovery gate (run.py recover).
"""
import argparse
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from mcp_transport import McpTransport  # noqa: E402

DEFAULT_ENTRY = os.environ.get("CHROME_DEVTOOLS_MCP_ENTRY", "")


def load_runner(skill_root):
    for sub in ("approvals", "transport", "orchestrator"):
        sys.path.insert(0, os.path.join(skill_root, sub))
    spec = importlib.util.spec_from_file_location("run_c8", os.path.join(skill_root, "orchestrator", "run.py"))
    run = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run)
    return run


def call(fn, *a, **kw):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        code = fn(*a, **kw)
    lines = out.getvalue().strip().splitlines()
    return code, (json.loads(lines[-1]) if lines else {})


class Relay:
    def __init__(self, run, runner, transport, project_id, log):
        self.run, self.r, self.t, self.pid, self.log = run, runner, transport, project_id, log

    def step(self, what, **kw):
        t0 = time.monotonic()
        code, res = call(self.r.advance, self.pid, **kw)
        self.log.append({"step": what, "code": code, "status": res.get("status") or res.get("error"),
                         "turn": res.get("turn_number"), "seconds": round(time.monotonic() - t0, 2),
                         "content_chars": len(res.get("content") or "")})
        return code, res

    def send(self, site, text, tmp):
        path = os.path.join(tmp, "out.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        code, res = self.step("send:" + site, reply_file=path, site=site)
        if (code, res.get("status")) != (0, "sent"):
            raise RuntimeError("send to %s stopped: %s" % (site, res.get("status") or res.get("error")))

    def read(self, site, timeout_s=180, poll_s=2.0):
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            code, res = self.step("read:" + site, site=site)
            if code == 0 and res.get("status") == "next_round_needed":
                return res["content"]
            if code != 0:
                raise RuntimeError("read from %s stopped: %s" % (site, res.get("status") or res.get("error")))
            time.sleep(poll_s)
        raise RuntimeError("no final reply from %s within %ss" % (site, timeout_s))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--skill-root", required=True)
    ap.add_argument("--chats", required=True, help="JSON file {chatgpt: url, muse: url}")
    ap.add_argument("--connect", required=True, help="autoConnect, or http://127.0.0.1:<port>")
    ap.add_argument("--node", default="node")
    ap.add_argument("--entry", default=DEFAULT_ENTRY, help="chrome-devtools-mcp 1.15.0 bin/chrome-devtools-mcp.js")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--project-id", default="P-MCP-RELAY")
    ap.add_argument("--seed", default="RC15-OSS-POC: give Muse one short, harmless test task.")
    ap.add_argument("--evidence", default=None, help="write the content-free step log here (JSON)")
    ap.add_argument("--synthetic-origins", action="store_true",
                    help="tests only: accept the local synthetic sites' origins")
    args = ap.parse_args(argv)
    with open(args.chats, encoding="utf-8") as f:
        chats = json.load(f)
    run = load_runner(os.path.abspath(args.skill_root))
    run.MAX_ROUNDS = max(run.MAX_ROUNDS, args.rounds * 2 + 1)      # configuration: turns = 2 per hop
    import adapter as adapter_mod
    if args.synthetic_origins:
        for site, url in chats.items():
            adapter_mod.SITE_ORIGINS[site] = url.split("/", 3)[0] + "//" + url.split("/", 3)[2]
    r = run.Runner(os.path.abspath(args.skill_root), mode="native_host")
    connect = ("autoConnect",) if args.connect == "autoConnect" else ("browserUrl", args.connect)
    t = McpTransport.start(args.node, args.entry, connect, chats, r.log_path, run.file_log)
    r.adapter.native_host_connected = lambda: True
    r.adapter._write_command = t.write
    r.adapter._wait_outbox = t.wait
    log, tmp = [], tempfile.mkdtemp()
    relay = Relay(run, r, t, args.project_id, log)
    result = {"rounds_completed": 0}
    try:
        if r._project(args.project_id) is None:
            call(r.create, "MCP transport relay PoC", args.project_id)
        relay.send("chatgpt", args.seed, tmp)
        task = relay.read("chatgpt")
        for n in range(1, args.rounds + 1):
            relay.send("muse", task, tmp)
            answer = relay.read("muse")
            relay.send("chatgpt", answer, tmp)
            task = relay.read("chatgpt")
            result["rounds_completed"] = n
        result["status"] = "completed"
    except RuntimeError as error:
        result.update(status="stopped", reason=str(error))
    finally:
        v = run.file_log.verify_log(r.log_path)
        msgs = r._messages(args.project_id)
        result.update(verify_ok=v["ok"], effective_messages=len(msgs),
                      turns=[m["turn_number"] for m in msgs],
                      blockers=run.file_log.recovery_blockers(run.file_log.read_records(r.log_path), args.project_id),
                      mcp_calls={k: sum(1 for c in t.calls if c[0] == k) for k in sorted({c[0] for c in t.calls})},
                      steps=log)
        t.close()
    if args.evidence:
        with open(args.evidence, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2)
    print(json.dumps({k: v for k, v in result.items() if k != "steps"}))
    return 0 if result.get("status") == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
