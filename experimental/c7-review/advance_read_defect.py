#!/usr/bin/env python3
"""Pre-existing defect check (read side): run.py advance (native_host mode, no reply file)
after a confirmed send. The host round trip is stubbed; ledger, adapter and run.py are real.
Usage: python advance_read_defect.py <extracted package or repository root>"""
import contextlib, importlib.util, io, os, subprocess, sys, tempfile, shutil
root = sys.argv[1]
skill = tempfile.mkdtemp()
for d in ("orchestrator", "transport", "approvals", "executors"):
    if os.path.isdir(os.path.join(root, d)):
        shutil.copytree(os.path.join(root, d), os.path.join(skill, d))
subprocess.run([sys.executable, os.path.join(skill, "orchestrator", "run.py"), "--skill-root", skill, "--mode",
                "browser_task", "create", "--topic", "t", "--project-id", "P-A"], check=True, capture_output=True)
sys.path.insert(0, os.path.join(skill, "orchestrator"))
spec = importlib.util.spec_from_file_location("runx", os.path.join(skill, "orchestrator", "run.py"))
run = importlib.util.module_from_spec(spec); spec.loader.exec_module(run)
r = run.Runner(skill, mode="native_host"); ad = r.adapter
ad.native_host_connected = lambda: True; ad._write_command = lambda c: None
state = {}
def wait(n, t):
    if state.get("sending"):
        return {"direction": "extension_to_coordinator", "envelope": {"type": "send_result", "nonce": n, "ok": True,
                "delivery": "message_sent", "message_id": "dom", "origin": "https://chatgpt.com"}}
    return {"direction": "extension_to_coordinator", "envelope": {"type": "read_result", "nonce": n, "found": True,
            "content": "SYNTH-REPLY", "reply_to_nonce": state["sent"], "streaming": False, "origin": "https://chatgpt.com"}}
ad._wait_outbox = wait
state["sending"] = True
res = ad.send("chatgpt", "RC15-SYNTH", "P-A"); state["sending"] = False; state["sent"] = res["nonce"]
try:
    with contextlib.redirect_stdout(io.StringIO()) as out:
        code = r.advance("P-A")
    print("advance (read) returned", code, out.getvalue().strip()[:100])
except Exception as e:
    print("advance (read) RAISED", type(e).__name__, str(e)[:90])
print("ledger kinds:", [x.get("kind") + ("/" + x.get("op") if x.get("op") else "") for x in run.file_log.read_records(r.log_path)])
