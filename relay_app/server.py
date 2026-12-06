"""Local console: a small JSON API + static UI on 127.0.0.1 only (Python standard library).

Every state-changing request needs the per-start token embedded in the page and a
loopback Host header, so other websites cannot drive the console. V2: meetings
(meeting.py) replace the round-based discussions of engine.py."""
import json
import os
import secrets
import shutil
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import platforms as P
from .browser import Browser, Refused, find_entry
from .engine import UserError, file_log
from .meeting import DEFAULT_BUDGET, MODES, Meetings
from .registry import Registry
from .search import Search

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}
DEFAULT_PROFILES = (("agent-chatgpt", "chatgpt", "https://chatgpt.com/", "ChatGPT"),
                    ("agent-muse", "muse", "https://muse.ai/", "Muse"))
SETTINGS = {"members": ["agent-chatgpt", "agent-muse"], "host": "agent-chatgpt", "mode": "free",
            "budget": dict(DEFAULT_BUDGET), "lang": "zh", "auto_connect": False, "connect": "autoConnect"}


class App:
    def __init__(self, data_dir, node="node", seed_profiles=True):
        os.makedirs(data_dir, exist_ok=True)
        self.data_dir, self.node = data_dir, node
        self.platforms = P.load(data_dir)
        self.registry = Registry(data_dir, self.platforms)
        self.settings_path = os.path.join(data_dir, "settings.json")
        self.settings = self._load_settings()
        if seed_profiles and not self.settings.get("profiles_seeded"):
            for aid, plat, url, name in DEFAULT_PROFILES:      # first run: ChatGPT and Muse, editable
                if aid not in self.registry.all():
                    try:
                        self.registry.upsert({"id": aid, "platform": plat, "url": url, "name": name})
                    except ValueError:                         # e.g. a test setup with other hosts
                        pass
            self.save_settings({"profiles_seeded": True})
        self.meetings = Meetings(data_dir, self.registry, self.platforms)
        self.browser = Browser(self.meetings.agent_views, self.platforms, self.meetings.log_path, file_log,
                               rebind=self.meetings.rebind)
        self.search = Search(data_dir, self.meetings.log_path, file_log)
        self.token = secrets.token_urlsafe(24)
        self.connecting = False

    # -- settings ------------------------------------------------------------------
    def _load_settings(self):
        s = json.loads(json.dumps(SETTINGS))
        if os.path.isfile(self.settings_path):
            with open(self.settings_path, encoding="utf-8") as f:
                s.update(json.load(f))
        return s

    def save_settings(self, data):
        allowed = set(SETTINGS) | {"profiles_seeded"}
        for k, v in (data or {}).items():
            if k not in allowed:
                continue
            if k == "budget":
                v = {b: max(1, min(int(v.get(b, DEFAULT_BUDGET[b])), 100000)) for b in DEFAULT_BUDGET}
            if k == "mode" and v not in MODES:
                continue
            self.settings[k] = v
        tmp = self.settings_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.settings, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.settings_path)
        return self.settings

    # -- browser ---------------------------------------------------------------------
    def connect(self, mode=None):
        mode = mode or self.settings.get("connect") or "autoConnect"
        self.connecting = True
        try:
            self.browser.connect(self.node, find_entry(self.data_dir), mode)
        finally:
            self.connecting = False
        self.meetings.set_browser(self.browser)
        self.save_settings({"auto_connect": True, "connect": mode})

    def auto_connect(self):
        if self.settings.get("auto_connect") and not self.browser.connected():
            try:
                self.connect()
            except Refused:
                pass                                           # shown in the UI; the user clicks Connect

    def disconnect(self):
        if self.meetings.active:
            self.meetings.pause(self.meetings.active)
        self.meetings.set_browser(None)
        self.browser.disconnect()

    def state(self):
        b = self.browser
        ms = [{k: m.get(k) for k in ("id", "title", "status", "updated", "created", "archived", "host", "members")}
              for m in self.meetings.list()]
        return {"browser": {"connected": b.connected(), "connecting": self.connecting, "mode": b.mode, "error": b.error,
                            "mcp_installed": bool(find_entry(self.data_dir)), "node": bool(shutil.which(self.node))},
                "settings": {k: v for k, v in self.settings.items() if k != "profiles_seeded"},
                "agents": list(self.registry.all().values()),
                "platforms": {k: {"name": v["name"], "verified": v.get("verified", False), "hosts": v["hosts"]}
                              for k, v in self.platforms.items()},
                "modes": list(MODES), "meetings": ms, "active": self.meetings.active}

    def find(self, q):
        q = (q or "").strip()
        titles = [{"meeting": m["id"], "no": None, "sender": None, "snippet": m["title"]} for m in self.meetings.list()
                  if q and q.lower() in (m["title"] + "\n" + m["goal"]).lower()]
        return titles + self.search.query(q)

    # -- API -------------------------------------------------------------------------
    def post(self, path, body):
        parts = path.strip("/").split("/")[1:]
        M = self.meetings
        if parts == ["connect"]:
            self.connect(body.get("mode"))
        elif parts == ["disconnect"]:
            self.disconnect()
        elif parts == ["settings"]:
            return {"settings": self.save_settings(body)}
        elif parts == ["agents"]:
            agent = self.registry.upsert(body)
            return {"agent": agent}
        elif parts[:1] == ["agents"] and len(parts) == 2 and body.get("delete"):
            self.registry.delete(parts[1])
        elif parts == ["meetings"]:
            if body.get("start", True) and not M.connected():
                raise UserError("not_connected", "connect Chrome first")
            mid = M.create(body.get("goal", ""), body.get("members") or [], body.get("host"), body.get("mode", "free"),
                           body.get("rules", ""), body.get("title", ""), body.get("duties"), body.get("budget"),
                           body.get("lang", self.settings.get("lang", "auto")))
            if body.get("start", True):
                M.start(mid)
            return {"id": mid}
        elif len(parts) == 3 and parts[0] == "meetings":
            mid, action = parts[1], parts[2]
            if action in ("start", "resume"):
                M.start(mid)
            elif action == "pause":
                M.pause(mid)
            elif action == "end":
                M.end(mid)
            elif action == "reopen":
                M.reopen(mid)
            elif action == "say":
                return {"no": M.say(mid, body.get("text", ""), body.get("targets"))}
            elif action == "goal":
                M.set_goal(mid, body.get("goal", ""))
            elif action == "host":
                M.set_host(mid, body["agent"])
            elif action == "replace":
                M.replace(mid, body["old"], body["new"])
            elif action == "request":
                M.request(mid, body.get("what"))
            elif action == "continue":
                M.extend_budget(mid, int(body.get("ai", 10)), int(body.get("minutes", 10)))
            elif action == "uncertain":
                M.resolve_uncertain(mid, body["agent"], bool(body.get("arrived")))
            elif action == "retry":
                M.retry(mid, body["agent"])
            elif action == "rebuild":
                M.rebuild_session(mid, body["agent"])
            elif action == "recover":
                return {"result": M.recover(mid)}
            elif action == "rename":
                M.rename(mid, body.get("title", ""))
            elif action == "archive":
                M.archive(mid, body.get("archived", True))
            elif action == "approve":
                return {"artifact": M.approve(mid, body["artifact"], body.get("approved", True))}
            else:
                raise ValueError("unknown action")
        else:
            raise ValueError("unknown request")
        return {"ok": True}

    def get(self, path, query):
        if path == "/api/state":
            return self.state()
        if path == "/api/tabs":
            return {"tabs": self.browser.bindable_tabs() if self.browser.connected() else []}
        if path == "/api/search":
            return {"results": self.find((query.get("q") or [""])[0])}
        parts = path.strip("/").split("/")[1:]
        if parts[:1] == ["meetings"] and len(parts) == 2:
            return self.meetings.view(parts[1])
        if parts[:1] == ["meetings"] and len(parts) == 3 and parts[2] in ("export.md", "export.txt"):
            return ("text/markdown" if parts[2].endswith(".md") else "text/plain", self.meetings.export_markdown(parts[1]))
        if parts[:1] == ["meetings"] and len(parts) == 4 and parts[2] == "artifacts":
            art, ext = os.path.splitext(parts[3])
            a = self.meetings.artifact(parts[1], art)
            head = "%s v%d (#%s, %s)\n\n" % (a["title"], a["version"], a["source_no"], a.get("by_name") or a["by"])
            return ("text/markdown" if ext == ".md" else "text/plain", ("# " if ext == ".md" else "") + head + a["content"])
        raise ValueError("unknown request")


def make_handler(app, port):
    allowed_hosts = {"127.0.0.1:%d" % port, "localhost:%d" % port}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8", filename=None):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if filename:
                self.send_header("Content-Disposition", 'attachment; filename="%s"' % filename)
            self.end_headers()
            self.wfile.write(data)

        def _host_ok(self):
            return self.headers.get("Host") in allowed_hosts

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, {"error": "forbidden"})
            u = urlparse(self.path)
            path = u.path
            if path.startswith("/api/"):
                try:
                    out = app.get(path, parse_qs(u.query))
                except (Refused, ValueError, OSError, KeyError) as error:
                    return self._send(400, {"error": str(error), "code": getattr(error, "code", None) or str(error)})
                if isinstance(out, tuple):
                    name = path.rstrip("/").split("/")[-1]
                    if name.startswith("export"):
                        name = path.split("/")[3] + os.path.splitext(name)[1]
                    return self._send(200, out[1].encode("utf-8"), out[0] + "; charset=utf-8", filename=name)
                return self._send(200, out)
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
    threading.Thread(target=app.auto_connect, daemon=True).start()   # daily use: reconnect by itself
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.browser.disconnect()
    return app
