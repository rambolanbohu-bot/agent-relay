#!/usr/bin/env python3
# Pre-existing defect found while testing R11 (not caused by candidate 7): run.py advance --reply-file in
# native_host mode appends the "sent" message with the send nonce, which the send_intent already holds;
# file_log dedup rejects it and advance raises after the send succeeded.
# Usage: python advance_send_defect.py <extracted package or repository root>
"""Does run.py advance (native_host mode, confirmed send) complete? Run against an extracted package."""
import contextlib, importlib.util, io, json, os, subprocess, sys, tempfile, shutil
root = sys.argv[1]
skill = tempfile.mkdtemp()
for d in ("orchestrator", "transport", "approvals", "executors"):
    if os.path.isdir(os.path.join(root, d)):
        shutil.copytree(os.path.join(root, d), os.path.join(skill, d))
subprocess.run([sys.executable, os.path.join(skill, "orchestrator", "run.py"), "--skill-root", skill, "--mode", "browser_task",
                "create", "--topic", "t", "--project-id", "P-A"], check=True, capture_output=True)
sys.path.insert(0, os.path.join(skill, "orchestrator"))
spec = importlib.util.spec_from_file_location("runx", os.path.join(skill, "orchestrator", "run.py"))
run = importlib.util.module_from_spec(spec); spec.loader.exec_module(run)
r = run.Runner(skill, mode="native_host"); ad = r.adapter
ad.native_host_connected = lambda: True; ad._write_command = lambda c: None
ad._wait_outbox = lambda n, t: {"direction": "extension_to_coordinator", "envelope": {"type": "send_result", "nonce": n,
    "ok": True, "delivery": "message_sent", "message_id": "dom", "origin": "https://chatgpt.com"}}
f = os.path.join(skill, "reply.txt"); open(f, "w").write("RC15-SYNTH-ROUND")
try:
    with contextlib.redirect_stdout(io.StringIO()) as out:
        code = r.advance("P-A", reply_file=f)
    print("advance returned", code, out.getvalue().strip()[:120])
except Exception as e:
    print("advance RAISED", type(e).__name__, str(e)[:100])
kinds = [x.get("kind") for x in run.file_log.read_records(r.log_path)]
print("ledger kinds:", kinds)
