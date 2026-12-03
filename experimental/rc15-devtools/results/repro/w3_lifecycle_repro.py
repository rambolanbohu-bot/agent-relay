"""Before/after W3 lifecycle evidence: real chrome-devtools-mcp 1.15.0 + real Chrome 151 (cloud Linux headless)."""
from common import *
sys.path.insert(0, REPO + "/experimental/windows-handoff")
import argparse, w_harness as wh
from devtools_session import DevToolsSession
from devtools_redact import find_leaks
srv = server(); port = srv.server_address[1]
EXT = ext_copy()
FL = ("--executablePath="+CHROME, "--chromeArg=--no-sandbox", "--chromeArg=--disable-crash-reporter",
      "--chromeArg=--load-extension="+EXT, "--chromeArg=--disable-features=DisableLoadExtensionCommandLineSwitch")
ev = {"environment": "cloud_linux_headless", "mcp": "chrome-devtools-mcp@1.15.0", "chrome": "151.0.7922.10",
      "note": "NOT Windows evidence; local fixture pages only; no real accounts"}
def browsers(prof):
    out = []
    for p in os.listdir("/proc"):
        if not p.isdigit(): continue
        try: a = open("/proc/%s/cmdline" % p, "rb").read().split(b"\0")
        except OSError: continue
        if a and a[0].endswith(b"chrome") and ("--user-data-dir=" + prof).encode() in a and not any(x.startswith(b"--type=") for x in a):
            out.append(int(p))
    return out
def fresh(name):
    d = "/tmp/prof-" + name; shutil.rmtree(d, ignore_errors=True); create_dedicated_profile(d); return d
def old(prof, mode):
    r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "old_probe.py"), NODE, ENTRY, CHROME, EXT, prof, mode], capture_output=True, text=True, timeout=120)
    return json.loads(r.stdout.strip().splitlines()[-1])

# 1. startup pages: configured "open specific pages", upstream still opens only about:blank
prof = fresh("startup"); os.makedirs(prof + "/Default")
json.dump({"session": {"restore_on_startup": 4, "startup_urls": ["http://127.0.0.1:%d/one" % port, "http://127.0.0.1:%d/two" % port]}}, open(prof + "/Default/Preferences", "w"))
s = DevToolsSession(NODE, ENTRY, extra_flags=FL, dedicated_profile=prof, timeout=60); s.start()
ev["startup_pages_setting_overridden"] = dd.check_pages(s, EXT_ID)["page_kinds"]; s.close()

# 2. OLD one-shot diagnose on fresh profiles (first launch) vs NEW one-shot with settle
ev["old_one_shot_fresh_profile"] = [old(fresh("old%d" % i), "collect")["sw"] for i in range(4)]
new = []
for i in range(4):
    p = fresh("new%d" % i)
    s = DevToolsSession(NODE, ENTRY, extra_flags=FL, dedicated_profile=p, timeout=60); s.start()
    r = dd.collect(s, EXT_ID, "cloud_linux_headless", settle_seconds=30)
    new.append({"sw": r["checks"]["service_worker"]["status"], "worker_state": r["checks"]["service_worker"].get("worker_state"),
                "first_listed_after_seconds": r["checks"]["readiness"]["first_listed_after_seconds"], "polls": r["checks"]["readiness"]["polls"]})
    s.close()
ev["new_one_shot_settle30_fresh_profile"] = new

# 3. OLD parser with two titled test tabs vs NEW
ev["old_with_titled_tabs"] = old(fresh("oldt"), "tabs:%d" % port)

# 4. NEW persistent session: one browser, operator-opened tabs, repeated W3 rounds, idle worker trace
prof = fresh("session")
other = fresh("unrelated")  # stands in for a browser the test did NOT start
bystander = subprocess.Popen([CHROME, "--headless=new", "--no-sandbox", "--disable-crash-reporter", "--user-data-dir=" + other, "about:blank"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(3)
s = DevToolsSession(NODE, ENTRY, extra_flags=FL, dedicated_profile=prof, timeout=60); s.start()
ready, _ = dd.observe_service_worker(s, EXT_ID, 30)
for n in ("one", "two"):  # operator opening two non-sensitive tabs (test-only raw call; product session cannot navigate)
    s._client.request("tools/call", {"name": "new_page", "arguments": {"url": "http://127.0.0.1:%d/%s" % (port, n)}})
pid0 = browsers(prof)
root = "/tmp/wroot"; shutil.rmtree(root, ignore_errors=True)
args = argparse.Namespace(root=root, simulate=True, extension_id=EXT_ID, settle_seconds=20.0, skill_root=None)
state = {"args": args, "session": s, "w3_attempts": 0, "commands": 0, "sleep": time.sleep, "clock": time.monotonic}
rounds = []
for i in range(3):
    out = wh.run_session_command(state, ["w3"])
    rounds.append({"w3_simulated_label": out["W3"], "worker_state": out["checks"]["worker_state"],
                   "service_worker": out["checks"]["service_worker"], "page_kinds": out["checks"]["page_kinds"],
                   "same_browser_pid": browsers(prof) == pid0})
trace = []
t0 = time.time()
while time.time() - t0 < 120:
    trace.append(dd.observe_service_worker(s, EXT_ID, 0)[0]["worker_state"]); time.sleep(10)
final_sw = dd.check_service_worker(s, EXT_ID)
ev["persistent_session"] = {"readiness": {k: ready[k] for k in ("worker_state", "polls", "first_listed_after_seconds")},
    "browser_processes_for_profile": len(pid0), "w3_rounds": rounds, "idle_120s_worker_state_every_10s": trace,
    "final_host_signal": final_sw.get("host_signal"), "final_reconnect_attempts": final_sw.get("reconnect_attempts"),
    "tabs_after_rounds": dd.check_pages(s, EXT_ID)["page_kinds"]}
# 5. second session while the first one holds the profile
s2 = DevToolsSession(NODE, ENTRY, extra_flags=FL, dedicated_profile=prof, timeout=60); s2.start()
ev["second_session_same_profile"] = dd.observe_service_worker(s2, EXT_ID, 10)[0]
s2.close()
s.close(); time.sleep(2)
ev["after_close"] = {"test_browser_processes": len(browsers(prof)), "unrelated_browser_still_running": bystander.poll() is None,
                     "profile_exit_type": json.load(open(prof + "/Default/Preferences")).get("profile", {}).get("exit_type")}
# 6. MCP server killed hard: does its Chrome go too (no orphan)?
s = DevToolsSession(NODE, ENTRY, extra_flags=FL, dedicated_profile=prof, timeout=60); s.start(); dd.observe_service_worker(s, EXT_ID, 10)
before = len(browsers(prof)); s._client.proc.kill(); s._client.proc.wait(); time.sleep(5)
ev["mcp_killed"] = {"browser_before": before, "browser_after_5s": len(browsers(prof))}
s.close()
bystander.terminate(); bystander.wait()
ev["leaks"] = find_leaks(ev)
print(json.dumps(ev, indent=1, sort_keys=True))
json.dump(ev, open(os.environ.get("RC15_W3_OUT", "w3-evidence.json"), "w"), indent=1, sort_keys=True)
