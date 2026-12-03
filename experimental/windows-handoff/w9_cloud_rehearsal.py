"""W9 procedure rehearsal: real Chrome + pinned real MCP + the real orchestrator file_log, run through
the actual harness commands. Labelled `simulated` (never Windows evidence); fixture tabs stand in for
the two logged-in sites and file_log send-intent/confirm pairs stand in for relay sends.

    RC15_REAL_CHROME=... RC15_REAL_NODE=... RC15_REAL_ENTRY=... python3 w9_cloud_rehearsal.py [--no-sandbox]
Prints one JSON document; the W9 gate is expected to FAIL only because nothing here is Windows.
"""
import http.server, json, os, shutil, subprocess, sys, tempfile, threading, time, urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
H = os.path.join(REPO, "experimental", "windows-handoff", "w_harness.py")
BASE = tempfile.mkdtemp(prefix="rc15-w9r-")
ROOT, PROF, CAND = BASE + "/root", BASE + "/profile", BASE + "/cand"
os.makedirs(ROOT); os.makedirs(CAND + "/orchestrator/state")
[shutil.copy(REPO + "/orchestrator/" + f, CAND + "/orchestrator/" + f) for f in ("file_log.py", "locking.py")]
LOG = CAND + "/orchestrator/state/discussion.jsonl"
NODE, ENTRY, CHROME = (os.environ[k] for k in ("RC15_REAL_NODE", "RC15_REAL_ENTRY", "RC15_REAL_CHROME"))
SANDBOX = ["--no-sandbox"] if "--no-sandbox" in sys.argv else []
env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
sys.path.insert(0, os.path.dirname(H)); import w_harness as w
w.set_context(w.CURRENT_CANDIDATE, None); w.new_batch(ROOT)
subprocess.run([sys.executable, REPO + "/experimental/rc15-devtools/devtools_profile.py", PROF], check=True,
               capture_output=True)
out = {}

def h(*a, check=True):
    done = subprocess.run([sys.executable, H, "--root", ROOT, "--simulate", *a], capture_output=True, text=True,
                          env=env, timeout=300)
    last = done.stdout.strip().splitlines()[-1] if done.stdout.strip() else done.stderr[-500:]
    try:
        return done.returncode, json.loads(last)
    except ValueError:
        return done.returncode, last

def relay_round(i):
    for n in (2 * i, 2 * i + 1):
        mid = "m%02d" % n
        subprocess.run([sys.executable, CAND + "/orchestrator/file_log.py", "send-intent", "--log", LOG,
                        "--message-id", mid, "--nonce", "n%02d" % n], check=True, capture_output=True)
        subprocess.run([sys.executable, CAND + "/orchestrator/file_log.py", "send-confirm", "--log", LOG,
                        "--message-id", mid, "--outcome", "sent"], check=True, capture_output=True)

class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers()
        self.wfile.write(b"<title>fixture</title>")
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
threading.Thread(target=srv.serve_forever, daemon=True).start()

t0 = time.time()
out["smoke"] = h("browser-smoke", "--chrome", CHROME, "--node", NODE, "--entry", ENTRY, *SANDBOX)
out["start"] = h("browser-start", "--chrome", CHROME, "--profile", PROF, "--headless", *SANDBOX)
port = out["start"][1]["identity"]["port"]
for site in ("chatgpt-fixture", "muse-fixture"):  # two test-only tabs (stand-ins for the logged-in sites)
    req = urllib.request.Request("http://127.0.0.1:%d/json/new?http://127.0.0.1:%d/%s" % (port, srv.server_address[1], site),
                                 method="PUT")
    urllib.request.urlopen(req, timeout=10).read()
out["second_start_refused"] = h("browser-start", "--chrome", CHROME, "--profile", PROF, "--headless", *SANDBOX)
out["session_without_connect"] = subprocess.run([sys.executable, H, "--root", ROOT, "session", "--node", NODE, "--entry",
                                                 ENTRY, "--profile", PROF], capture_output=True, text=True, env=env).stdout.strip()
ctl = BASE + "/s2.txt"; open(ctl, "w").close()
s2 = subprocess.Popen([sys.executable, H, "--root", ROOT, "--simulate", "session", "--connect", "--node", NODE, "--entry",
                       ENTRY, "--profile", PROF, "--skill-root", CAND, "--control-file", ctl, "--settle-seconds", "10"],
                      stdout=subprocess.PIPE, text=True, env=env)
lines = []
threading.Thread(target=lambda: [lines.append(json.loads(l)) for l in s2.stdout if l.strip()], daemon=True).start()
def wait_for(pred, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        for l in list(lines):
            if pred(l): return l
        time.sleep(0.3)
    raise SystemExit("timeout waiting: %s" % lines[-3:])
def cmd(c):
    with open(ctl, "a") as f: f.write(c + "\n")
out["s2_ready"] = wait_for(lambda l: "session" in l)["session"]
relay_round(0)                                  # round 1
cmd("browser w9-before"); out["before"] = wait_for(lambda l: l.get("browser") == "w9-before")["result"]
relay_round(1)                                  # round 2 starts ...
out["kill"] = h("mcp-kill", "--profile", PROF)  # ... MCP force-killed mid round 2
time.sleep(2)
out["killed"] = h("browser-status", "--profile", PROF, "--label", "w9-mcp-killed", "--skill-root", CAND)[1]["result"]
relay_round(2)                                  # relay continues with MCP down
out["after_relay"] = h("browser-status", "--profile", PROF, "--label", "w9-after-relay", "--skill-root", CAND)[1]["result"]
cmd("browser w9-after-mcp-restart")
out["after_restart"] = wait_for(lambda l: l.get("browser") == "w9-after-mcp-restart")["result"]
out["gate"] = h("w9-gate", "--sent", "6", "--replied", "6")
cmd("quit"); s2.wait(timeout=60)
out["after_quit_status"] = h("browser-status", "--profile", PROF, "--label", "check")[1]["result"]
out["stop"] = h("browser-stop", "--profile", PROF)
out["after_stop"] = h("browser-status", "--profile", PROF, "--label", "check")[1]["result"]
out["leakscan"] = h("leakscan")
out["seconds"] = round(time.time() - t0, 1)
srv.shutdown(); srv.server_close()
shutil.rmtree(BASE, ignore_errors=True)
print(json.dumps(out, indent=1, sort_keys=True, default=str))

# Self-check: everything except the Windows label must already hold.
snaps = [out[k] for k in ("before", "killed", "after_relay", "after_restart")]
ident = {json.dumps(r.get("identity"), sort_keys=True) for r in snaps}
gate_problems = set(out["gate"][1]["checks"]["problems"])
expected = {"not_windows:w9-before", "not_windows:w9-mcp-killed", "not_windows:w9-after-relay",
            "not_windows:w9-after-mcp-restart", "mcp_kill_missing"}  # the kill record is not Windows either
failures = [name for name, ok in (
    ("smoke", out["smoke"][1].get("browser_smoke") == "PASS"),
    ("all_verified", all(r.get("verified") for r in snaps)),
    ("same_browser", len(ident) == 1),
    ("mcp_counts", [r.get("mcp_clients") for r in snaps] == [1, 0, 0, 1]),
    ("one_browser", all(r.get("browser_processes") == 1 for r in snaps)),
    ("tabs_kept", out["after_restart"]["page_kinds"]["web_page"] >= 2),
    ("mcp_restarted", out["after_restart"]["session_spawns"] > out["before"]["session_spawns"]),
    ("ledger", [r["ledger"]["ledger_records"] for r in snaps] == [4, 8, 12, 12]),
    ("killed_one", out["kill"][1].get("killed") == 1),
    ("second_start_refused", out["second_start_refused"][1].get("reason") == "browser_already_running"),
    ("needs_connect", "_session_needs_connect" in out["session_without_connect"]),
    ("browser_survives_quit", out["after_quit_status"].get("verified") is True
     and out["after_quit_status"].get("mcp_clients") == 0),
    ("stopped", out["stop"][1].get("stopped") is True and out["after_stop"].get("reason") == "no_browser_lease"),
    ("gate_only_not_windows", gate_problems == expected),
    ("no_leaks", out["leakscan"][1].get("leaks") == []),
) if not ok]
print(json.dumps({"rehearsal": "PASS" if not failures else "FAIL", "failures": failures}))
sys.exit(1 if failures else 0)
