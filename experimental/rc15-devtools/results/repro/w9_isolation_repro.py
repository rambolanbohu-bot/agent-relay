from common import *
import signal
from devtools_probe import StdioClient, negotiate
srv = server(); port = srv.server_address[1]
def browsers(prof):
    out=[]
    for p in os.listdir("/proc"):
        if not p.isdigit(): continue
        try: exe=os.readlink("/proc/%s/exe"%p); cmd=open("/proc/%s/cmdline"%p,"rb").read().decode(errors="replace")
        except OSError: continue
        if exe.endswith("/chrome") and ("--user-data-dir="+prof) in cmd and "--type=" not in cmd: out.append(int(p))
    return out
res={}
# E1: kill -9 the MCP server of a persistent session
prof="/tmp/w9-e1"; shutil.rmtree(prof,ignore_errors=True); create_dedicated_profile(prof)
s=DevToolsSession(NODE,ENTRY,extra_flags=flags(True),dedicated_profile=prof,timeout=20); s.start()
dd.observe_service_worker(s,EXT_ID,15)
s._client.request("tools/call",{"name":"new_page","arguments":{"url":"http://127.0.0.1:%d/relay-tab"%port}})
b0=browsers(prof); s._client.proc.kill(); s._client.proc.wait(); time.sleep(5)
res["E1_kill_mcp"]={"browser_before":len(b0),"browser_after_5s":len(browsers(prof))}
s.close()
# E2: MCP hangs (SIGSTOP) -> what does the session do on its next call?
prof="/tmp/w9-e2"; shutil.rmtree(prof,ignore_errors=True); create_dedicated_profile(prof)
s=DevToolsSession(NODE,ENTRY,extra_flags=flags(True),dedicated_profile=prof,timeout=8,max_restarts=1,sleep=lambda x:None); s.start()
dd.observe_service_worker(s,EXT_ID,15)
b0=browsers(prof); os.kill(s._client.proc.pid, signal.SIGSTOP)
t=time.time(); r=dd.check_pages(s,EXT_ID); took=time.time()-t
time.sleep(3)
res["E2_mcp_hang"]={"browser_before":len(b0),"check_after_hang":r,"seconds":round(took,1),
   "browser_after_session_recovery":len(browsers(prof)),"session_state":s.state}
s.close()
for p in browsers(prof): os.kill(p,9)
# E3: Chrome started separately on the dedicated profile; MCP connects; then MCP is killed
prof="/tmp/w9-e3"; shutil.rmtree(prof,ignore_errors=True); create_dedicated_profile(prof)
ext=ext_copy()
chrome=subprocess.Popen([CHROME,"--headless=new","--no-sandbox","--disable-crash-reporter","--user-data-dir="+prof,
    "--remote-debugging-port=0","--load-extension="+ext,"--disable-features=DisableLoadExtensionCommandLineSwitch",
    "http://127.0.0.1:%d/relay-tab"%port],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
for _ in range(50):
    if os.path.exists(prof+"/DevToolsActivePort"): break
    time.sleep(0.2)
c=StdioClient(NODE,ENTRY,20,("--autoConnect","--userDataDir="+prof,"--categoryExtensions","--no-usage-statistics","--no-performance-crux"))
negotiate(c)
r=c.request("tools/call",{"name":"list_pages","arguments":{}})
txt="\n".join(x.get("text","") for x in r.get("content",[]))
listed = "relay-tab" in txt
c.proc.kill(); c.proc.wait(); time.sleep(5)
res["E3_connect_mode"]={"connected_and_listed_relay_tab":listed,"chrome_alive_after_mcp_killed":chrome.poll() is None,
    "debug_port_file_in_profile":os.path.exists(prof+"/DevToolsActivePort")}
chrome.kill(); chrome.wait()
print(json.dumps(res,indent=1))
