from common import *
import signal, importlib
import devtools_session, devtools_diagnostics as dd2
srv = server(); port = srv.server_address[1]
def browsers(prof):
    out=[]
    for p in os.listdir("/proc"):
        if not p.isdigit(): continue
        try: exe=os.readlink("/proc/%s/exe"%p); cmd=open("/proc/%s/cmdline"%p,"rb").read().decode(errors="replace")
        except OSError: continue
        if exe.endswith("/chrome") and ("--user-data-dir="+prof) in cmd and "--type=" not in cmd: out.append(int(p))
    return out
prof="/tmp/w9-e2b"; shutil.rmtree(prof,ignore_errors=True); create_dedicated_profile(prof)
s=devtools_session.DevToolsSession(NODE,ENTRY,extra_flags=flags(True),dedicated_profile=prof,timeout=8,max_restarts=1,sleep=lambda x:None); s.start()
dd2.observe_service_worker(s,EXT_ID,15)
s._client.request("tools/call",{"name":"new_page","arguments":{"url":"http://127.0.0.1:%d/relay-tab"%port}})
b0=browsers(prof); pid=s._client.proc.pid
os.kill(pid, signal.SIGSTOP)
hung=[dd2.check_pages(s,EXT_ID) for _ in range(2)]
alive_during=browsers(prof)
os.kill(pid, signal.SIGCONT); time.sleep(1)
after=dd2.check_pages(s,EXT_ID)
out={"browser_before":b0==browsers(prof) and len(b0),"checks_while_hung":hung,"browser_kept_while_hung":alive_during==b0,
     "after_resume":{k:after.get(k) for k in ("status","page_kinds")},"same_mcp_process":s._client.proc.pid==pid,
     "same_browser_after_resume":browsers(prof)==b0,"session_state":s.state}
s.close(); time.sleep(2); out["browser_after_session_close"]=len(browsers(prof))
print(json.dumps(out,indent=1))
