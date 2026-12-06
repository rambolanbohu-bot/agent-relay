"""Shared helpers for the W3 lifecycle reproduction (cloud Linux, real Chrome, local fixtures)."""
import os, sys, json, time, http.server, threading, subprocess, shutil
# Cloud sandbox only: crashpad needs a writable HOME or Chrome dumps core at launch.
import os as _o; _o.makedirs("/tmp/h", exist_ok=True); _o.environ.update(HOME="/tmp/h", XDG_CONFIG_HOME="/tmp/h", XDG_CACHE_HOME="/tmp/h")
REPO = _o.path.abspath(_o.path.join(_o.path.dirname(__file__), "..", "..", "..", ".."))
sys.path.insert(0, REPO + "/experimental/rc15-devtools")
from devtools_session import DevToolsSession, create_dedicated_profile
import devtools_diagnostics as dd
# Same variables as test_real_cloud_chrome.py (RC15_REAL_EXT is not needed: a copy is made).
NODE = os.environ.get("RC15_REAL_NODE") or shutil.which("node")
ENTRY = os.environ["RC15_REAL_ENTRY"]
CHROME = os.environ["RC15_REAL_CHROME"]
EXT_SRC = REPO + "/transport/extension"
EXT_ID = "jeelmedmciafjnfdpnjgbgipplcddhka"
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type","text/html"); self.end_headers()
        self.wfile.write(("<title>t</title><p>fixture %s</p>" % self.path).encode())
    def log_message(self,*a): pass
def server():
    s = http.server.ThreadingHTTPServer(("127.0.0.1",0),H)
    threading.Thread(target=s.serve_forever,daemon=True).start(); return s
def ext_copy():
    d = os.path.join(os.environ.get("TMPDIR", "/tmp"), "rc15ext")
    shutil.rmtree(d, ignore_errors=True); shutil.copytree(EXT_SRC, d); return d
def flags(ext=True, extra=()):
    f = ["--executablePath="+CHROME, "--chromeArg=--no-sandbox", "--chromeArg=--disable-crash-reporter"]
    if ext:
        f += ["--chromeArg=--load-extension="+ext_copy(), "--chromeArg=--disable-features=DisableLoadExtensionCommandLineSwitch"]
    return tuple(f)+tuple(extra)
def chrome_procs():
    out = subprocess.run("ps -eo pid,args | grep -E 'chrome.*--user-data-dir|chrome-devtools-mcp' | grep -v grep | grep -v 'type=' | cut -c1-150", shell=True, capture_output=True, text=True).stdout
    return [l for l in out.splitlines() if l.strip()]
def raw(session, name, args=None):
    r = session._client.request("tools/call", {"name": name, "arguments": args or {}})
    return dd.__dict__.get("x") or "\n".join(c.get("text","") for c in r.get("content",[]))
