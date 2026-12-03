# Runs the OLD (pre-fix) code: one-shot collect on a given profile, or check_service_worker with titled tabs.
import os, sys, json, time
os.makedirs("/tmp/h", exist_ok=True); os.environ.update(HOME="/tmp/h", XDG_CONFIG_HOME="/tmp/h", XDG_CACHE_HOME="/tmp/h")
# OLD_CODE_DIR: devtools_*.py exported from the pre-fix commit (git show 486e0cf:experimental/rc15-devtools/<f>)
sys.path.insert(0, os.environ["OLD_CODE_DIR"])
from devtools_session import DevToolsSession
import devtools_diagnostics as dd
node, entry, chrome, ext, prof, mode = sys.argv[1:7]
fl = ("--executablePath="+chrome, "--chromeArg=--no-sandbox", "--chromeArg=--disable-crash-reporter",
      "--chromeArg=--load-extension="+ext, "--chromeArg=--disable-features=DisableLoadExtensionCommandLineSwitch")
s = DevToolsSession(node, entry, extra_flags=fl, dedicated_profile=prof, timeout=60); s.start()
if mode == "collect":
    r = dd.collect(s, "jeelmedmciafjnfdpnjgbgipplcddhka", "cloud_linux_headless")
    print(json.dumps({"sw": r["checks"]["service_worker"].get("status"), "ext": r["checks"]["extension"].get("status")}))
else:
    port = mode.split(":")[1]
    s.call("list_pages")
    for n in ("one", "two"):
        s._client.request("tools/call", {"name": "new_page", "arguments": {"url": "http://127.0.0.1:%s/%s" % (port, n)}})
    time.sleep(3)
    print(json.dumps({"sw": dd.check_service_worker(s, "jeelmedmciafjnfdpnjgbgipplcddhka").get("status"),
                      "pages": dd.check_pages(s, "jeelmedmciafjnfdpnjgbgipplcddhka").get("status")}))
s.close()
