"""Local console: a small JSON API + static UI on 127.0.0.1 only (Python standard library).

Every state-changing request needs the per-start token embedded in the page and a
loopback Host header, so other websites cannot drive the console."""
import json
import os
import re
import secrets
import shutil
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from . import platforms as P
from .browser import Browser, Refused, find_entry
from .engine import MODES, MODE_ZH, Engine, UserError, file_log
from .registry import Registry

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8"}


class App:
    def __init__(self, data_dir, node="node"):
        os.makedirs(data_dir, exist_ok=True)
        self.data_dir, self.node = data_dir, node
        self.platforms = P.load(data_dir)
        self.registry = Registry(data_dir, self.platforms)
        self.engine = Engine(data_dir, self.registry)
        self.browser = Browser(self.registry.all, self.platforms, self.engine.log_path, file_log,
                               rebind=self.registry.rebind)
        self.engine.set_hooks(None)
        self.token = secrets.token_urlsafe(24)

    def state(self):
        b = self.browser
        return {"browser": {"connected": b.connected(), "mode": b.mode, "error": b.error,
                            "mcp_installed": bool(find_entry(self.data_dir)), "node": bool(shutil.which(self.node))},
                "agents": list(self.registry.all().values()),
                "platforms": {k: {"name": v["name"], "verified": v.get("verified", False), "hosts": v["hosts"]}
                              for k, v in self.platforms.items()},
                "modes": MODES, "modes_zh": MODE_ZH, "browser_events": self.browser.events[-20:],
                "discussions": [{k: d.get(k) for k in ("id", "question", "status", "mode", "created", "round")}
                                for d in self.engine.list()]}

    def discussion(self, did):
        v = self.engine.view(did)
        d = v["discussion"]
        cur, plan = d.get("round", 0), d.get("plans", {}).get(str(d.get("round", 0)), {})
        final_label = "final-%d" % cur
        status = {}
        for a in d["agents"]:
            e = v["rounds"].get(cur, {}).get(a, {})
            if a in d.get("dropped", {}):
                st = "left"
            elif a in d.get("issues", {}):
                st = "error"
            elif d["phase"] == "synthesis" and v["rounds"].get(final_label, {}).get(a, {}).get("sent") \
                    and not v["final_current"]:
                st = "thinking"
            elif a in plan.get("targets", []) and e.get("reply"):
                st = "done"
            elif a in plan.get("targets", []) and e.get("sent"):
                st = "thinking"
            elif a in plan.get("targets", []) and d["status"] in ("running", "pausing"):
                st = "waiting"
            else:
                st = "idle"
            status[a] = {"state": st, "issue": d.get("issues", {}).get(a)}
        agreed = sorted({x for n in v["notes"].values() for x in n.get("agreed", [])})
        disagree = sorted({x for n in v["notes"].values() for x in n.get("disagree", [])})
        return {"d": {k: d.get(k) for k in ("id", "question", "goal", "mode", "agents", "names", "roles", "platforms",
                                            "lang", "status", "phase", "round", "max_rounds", "max_minutes",
                                            "synthesizer", "requirements", "dropped", "issues", "issue_detail",
                                            "incomplete", "events")},
                "spare_agents": [{"id": a["id"], "name": a["name"]} for a in self.registry.all().values()
                                 if a["id"] not in d["agents"]],
                "plan": plan, "agent_status": status, "stream": v["stream"], "final": v["final"],
                "agreed": agreed, "disagree": disagree, "blockers": v["blockers"], "uncertain": v["uncertain"],
                "rejected": v["rejected"]}

    def precheck(self, agents):
        """Read (never change) each bound chat's model and banner state. Returns the agents that
        need the user's attention: not the preferred model (ChatGPT: Instant), model unreadable,
        or the chat already shows a quota/error banner."""
        out, reg = {}, self.registry.all()
        for aid in agents:
            a = reg.get(aid)
            if not a or not self.browser.connected():
                continue
            cfg = self.platforms.get(a["platform"], {})
            try:
                _, st = self.browser.script(aid, P.probe)
            except Refused as error:
                out[aid] = {"name": a["name"], "problem": "tab", "detail": str(error)}
                continue
            if st.get("unavailable"):
                out[aid] = {"name": a["name"], "problem": "unavailable", "detail": st["unavailable"]}
            elif cfg.get("preferred_model") and not (st.get("model") and re.search(cfg["preferred_model"], st["model"], re.I)):
                out[aid] = {"name": a["name"], "problem": "model", "model": st.get("model"),
                            "expected": cfg.get("preferred_model_label")}
        return out

    def connect(self, mode):
        self.browser.connect(self.node, find_entry(self.data_dir), mode)
        self.engine.set_hooks(self.browser)

    def disconnect(self):
        for d in self.engine.list():
            if d["status"] == "running":
                self.engine.pause(d["id"])
        self.browser.disconnect()
        self.engine.set_hooks(None)

    def post(self, path, body):
        parts = path.strip("/").split("/")[1:]
        e = self.engine
        if parts == ["connect"]:
            self.connect(body.get("mode") or "autoConnect")
        elif parts == ["disconnect"]:
            self.disconnect()
        elif parts == ["agents"]:
            agent = self.registry.upsert(body)
            if body.get("page") is not None and self.browser.connected():
                self.browser.pin(agent["id"], int(body["page"]))
            return {"agent": agent}
        elif parts[:1] == ["agents"] and body.get("delete"):
            self.registry.delete(parts[1])
        elif parts == ["discussions"]:
            if not self.browser.connected() and self.engine.hooks is None:
                raise UserError("not_connected", "connect Chrome first")
            checks = self.precheck(body.get("agents") or [])
            if checks and not body.get("confirmed"):
                return {"needs_confirm": checks}           # the user switches the model in the chat, or confirms
            did = e.create(body.get("question", ""), body.get("agents") or [], body.get("mode", "collaborate"),
                           body.get("goal", ""), body.get("max_rounds", 2), body.get("max_minutes", 30),
                           body.get("synthesizer"), body.get("reply_timeout_s", 300), body.get("lang", "auto"),
                           body.get("context_chars", 1800))
            e.start(did)
            return {"id": did}
        elif len(parts) == 3 and parts[0] == "discussions":
            did, action = parts[1], parts[2]
            if action in ("pause", "stop", "finish", "recover"):
                return {"result": getattr(e, action)(did)}
            if action == "resume":
                e.start(did)
            elif action == "require":
                e.add_requirement(did, body.get("text", ""))
            elif action == "uncertain":
                e.resolve_uncertain(did, body["agent"], bool(body.get("arrived")))
            elif action == "drop":
                e.drop(did, body["agent"])
            elif action == "replace":
                e.replace(did, body["old"], body["new"])
            elif action == "synthesizer":
                e.set_synthesizer(did, body["agent"])
            else:
                raise ValueError("unknown action")
        else:
            raise ValueError("unknown request")
        return {"ok": True}


def make_handler(app, port):
    allowed_hosts = {"127.0.0.1:%d" % port, "localhost:%d" % port}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _host_ok(self):
            return self.headers.get("Host") in allowed_hosts

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, {"error": "forbidden"})
            path = urlparse(self.path).path
            try:
                if path == "/api/state":
                    return self._send(200, app.state())
                if path == "/api/tabs":
                    return self._send(200, {"tabs": app.browser.bindable_tabs()})
                if path.startswith("/api/discussions/") and path.endswith("/export.md"):
                    did = path.split("/")[3]
                    return self._send(200, app.engine.export_markdown(did).encode("utf-8"),
                                      "text/markdown; charset=utf-8")
                if path.startswith("/api/discussions/"):
                    return self._send(200, app.discussion(path.split("/")[3]))
            except (Refused, ValueError, OSError, KeyError) as error:
                return self._send(400, {"error": str(error), "code": getattr(error, "code", None) or str(error)})
            name = "index.html" if path == "/" else path.lstrip("/")
            full = os.path.normpath(os.path.join(STATIC, name))
            if not full.startswith(STATIC) or not os.path.isfile(full):
                return self._send(404, {"error": "not found"})
            with open(full, "rb") as f:
                data = f.read()
            if name == "index.html":
                data = data.replace(b"__RELAY_TOKEN__", app.token.encode())
            return self._send(200, data, TYPES.get(os.path.splitext(full)[1], "application/octet-stream"))

        def do_POST(self):
            if not self._host_ok() or self.headers.get("X-Relay-Token") != app.token:
                return self._send(403, {"error": "forbidden"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
                return self._send(200, app.post(urlparse(self.path).path, body))
            except (Refused, ValueError, OSError, KeyError, TypeError) as error:
                return self._send(400, {"error": str(error), "code": getattr(error, "code", None) or str(error)})

    return H


def serve(data_dir, port=8770, open_browser=True, node="node"):
    app = App(data_dir, node)
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app, port))
    url = "http://127.0.0.1:%d/" % port
    print("Agent Relay console: " + url)
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.browser.disconnect()
    return app
