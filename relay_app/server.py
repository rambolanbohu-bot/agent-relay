"""Local console: a small JSON API + static UI on 127.0.0.1 only (Python standard library).

Every state-changing request needs the per-start token embedded in the page and a
loopback Host header, so other websites cannot drive the console. V2: meetings
(meeting.py) replace the round-based discussions of engine.py."""
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import platforms as P
from . import instance, storage
from .browser import Browser, Refused, _json_of, find_entry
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
            "budget": dict(DEFAULT_BUDGET), "lang": "zh", "auto_connect": False, "connect": "autoConnect",
            "launch_chrome": True, "chrome_path": "", "focus_audit": False, "submit_mode": "enter"}
CHROME_PATHS = [r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
                r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
                r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/usr/bin/google-chrome", "/usr/bin/google-chrome-stable"]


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
        self.browser.load_drafts(os.path.join(data_dir, "drafts.json"))   # Relay's own unsent drafts + owner
        self._apply_browser_settings()
        self.token = secrets.token_urlsafe(24)
        self.connecting = False
        self.build = instance.build_info(data_dir)
        self._platform_lock = threading.Lock()

    # -- settings ------------------------------------------------------------------
    def _load_settings(self):
        s = json.loads(json.dumps(SETTINGS))
        if os.path.isfile(self.settings_path):
            with open(self.settings_path, encoding="utf-8") as f:
                s.update(json.load(f))
        return s

    def _apply_browser_settings(self):
        b = getattr(self, "browser", None)
        if b is not None:
            b.focus_audit = bool(self.settings.get("focus_audit")) or os.environ.get("RELAY_FOCUS_AUDIT") == "1"
            b.submit_mode = os.environ.get("RELAY_SUBMIT_MODE") or self.settings.get("submit_mode") or "enter"

    def save_settings(self, data):
        allowed = set(SETTINGS) | {"profiles_seeded"}
        for k, v in (data or {}).items():
            if k not in allowed:
                continue
            if k == "budget":
                v = {b: max(1, min(int(v.get(b, DEFAULT_BUDGET[b])), 100000)) for b in DEFAULT_BUDGET}
            if k == "mode" and v not in MODES:
                continue
            if k == "submit_mode" and v not in ("enter", "click"):
                continue
            self.settings[k] = v
        storage.write_json(self.settings_path, self.settings)
        self._apply_browser_settings()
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

    def chrome_path(self):
        for p in [self.settings.get("chrome_path")] + CHROME_PATHS:
            p = os.path.expandvars(p or "")
            if p and os.path.isfile(p):
                return p
        return None

    def launch_chrome(self):
        """Start the user's normal Chrome (own profile) without opening a window, so the saved
        connection can be made. Chrome's own permission prompt still has to be answered."""
        path = self.chrome_path()
        if not path:
            return False
        if sys.platform == "win32":      # via "start": Chrome is not left as a child of Agent Relay
            subprocess.Popen('start "" "%s" --no-startup-window' % path, shell=True, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, close_fds=True)
        else:
            subprocess.Popen([path, "--no-startup-window"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             stdin=subprocess.DEVNULL, close_fds=True, start_new_session=True)
        return True

    def auto_connect(self):
        """Daily start: connect to the running Chrome with the saved setting; if that fails and
        Chrome is not running, start it (no window) and try again."""
        if not self.settings.get("auto_connect") or self.browser.connected():
            return
        for attempt in range(4):
            try:
                self.connect()
                return
            except Refused:
                if attempt == 0 and self.settings.get("launch_chrome") and \
                        self.settings.get("connect", "autoConnect") == "autoConnect" and self.launch_chrome():
                    time.sleep(4)
                else:
                    time.sleep(3)

    def disconnect(self):
        if self.meetings.active:
            self.meetings.pause(self.meetings.active)
        self.meetings.set_browser(None)
        self.browser.disconnect()

    def discover(self):
        """The AI pages open in Chrome and, per saved AI profile, whether its site is open and
        usable (signed in, no quota banner). Reads only page state, never chat content."""
        if not self.browser.connected():
            return {"tabs": [], "profiles": {aid: "offline" for aid in self.registry.all()}}
        tabs = self.browser.bindable_tabs()
        status = {}
        for aid, agent in self.registry.all().items():
            mine = [t for t in tabs if t["platform"] == agent["platform"]]
            if not mine:
                status[aid] = "missing"
                continue
            tab = next((t for t in mine if not t["bound_to"]), mine[0])
            try:
                cfg = self.platforms[agent["platform"]]
                r = _json_of(self.browser._call("evaluate_script", {"pageId": tab["page"],
                                                                   "function": P.probe(cfg)}, aid))
                status[aid] = "login" if r.get("login") else "quota" if r.get("unavailable") == "quota" else \
                    "ready" if r.get("ok") and not r.get("unavailable") else "unsupported"
            except (Refused, ValueError, KeyError):
                status[aid] = "unsupported"
        return {"tabs": tabs, "profiles": status}

    def add_compatible_platform(self, body):
        """Business patch: a new site, checked with a similar platform's page template on one
        open HTTPS chat; saved to relay_data/platforms.json."""
        url = (body.get("url") or "").strip()
        if not self.browser.connected():
            raise UserError("not_connected", "connect Chrome first")
        with self._platform_lock:
            cfg = P.compatible_chat(self.platforms, url, body.get("template"), (body.get("name") or "").strip())
            matches = [pid for pid, address in self.browser.pages() if address == url]
            if len(matches) != 1:
                raise UserError("unsupported_chat_page", "open exactly one tab with the complete chat URL")
            result = _json_of(self.browser._call("evaluate_script", {"pageId": matches[0], "function": P.probe(cfg, url)}, None))
            if (not result.get("ok") or not result.get("document_readiness_verified")
                    or result.get("origin") != P.split_url(url)[0]):
                raise UserError("unsupported_chat_page", "the selected template did not identify the chat")
            key = "custom-" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
            path = os.path.join(self.data_dir, "platforms.json")
            overrides = {}
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as f:
                    overrides = json.load(f)
            overrides[key] = cfg
            storage.write_json(path, overrides, indent=2)
            self.platforms[key] = cfg
            agent = self.registry.upsert({"platform": key, "url": url, "name": body.get("name") or cfg["name"]})
            return {"platform": key, "agent": agent}

    def state(self):
        b = self.browser
        ms = [{k: m.get(k) for k in ("id", "title", "status", "updated", "created", "archived", "host", "members")}
              for m in self.meetings.list()]
        return {"build": {k: self.build[k] for k in ("sha", "build")}, "browser": {"connected": b.connected(), "connecting": self.connecting, "mode": b.mode, "error": b.error,
                            "mcp_installed": bool(find_entry(self.data_dir)), "node": bool(shutil.which(self.node))},
                "settings": {k: v for k, v in self.settings.items() if k != "profiles_seeded"},
                "agents": list(self.registry.all().values()),
                "platforms": {k: {"name": v["name"], "verified": v.get("verified", False), "hosts": v["hosts"]}
                              for k, v in self.platforms.items()},
                "modes": list(MODES), "meetings": ms, "active": self.meetings.active,
                "capabilities": {k: P.caps_summary(k) for k in self.platforms}}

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
        elif parts == ["platforms"]:
            return self.add_compatible_platform(body)
        elif parts == ["inspect"]:                     # read-only page structure (Settings -> Diagnostics)
            if not self.browser.connected():
                raise UserError("not_connected", "connect Chrome first")
            mid = self.meetings.active
            agents = [body["agent"]] if body.get("agent") else (self.meetings.get(mid)["members"] if mid else [])
            return {"meeting": mid, "pages": [self.browser.inspect(a) for a in agents]}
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
                return {"no": M.say(mid, body.get("text", ""), body.get("targets"), body.get("files"))}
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
            elif action == "clear_composer":
                if not body.get("confirmed"):
                    raise UserError("confirm_needed", "confirm the clean-up of this message box")
                M.clear_composer(mid, body["agent"])
            elif action == "skip_files":
                M.skip_files(mid, body["agent"])
            elif action == "bind":
                M.bind_tab(mid, body["agent"], body["page"])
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
        if path == "/api/version":
            return self.build
        if path == "/api/tabs":
            return self.discover()
        if path == "/api/diagnostics":            # technical; shown only under Settings → Diagnostics
            b = self.browser
            return {"focus_audit": b.focus_audit, "submit_mode": b.submit_mode, "focus_log": b.focus_log[-100:],
                    "last_submit": b.last_submit, "completion": b.last_completion,
                    "delivery_log": b.delivery_log[-100:], "build": self.build, "last_fill": b.last_fill,
                    "parse_log": b.parse_log[-50:],
                    "drafts": [{k: d.get(k) for k in ("agent", "meeting", "nonce", "t")} for d in b.drafts],
                    "completion_log": b.completion_log[-100:], "errors": self.meetings.error_log[-20:],
                    "browser_events": b.events[-50:], "storage_error": self.meetings.storage_error,
                    "connected": b.connected()}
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
                data = data.replace(b"__RELAY_TOKEN__", app.token.encode()).replace(
                    b"__RELAY_BUILD__", app.build["build"].encode())
            return self._send(200, data, TYPES.get(os.path.splitext(full)[1], "application/octet-stream"))

        def do_POST(self):
            if not self._host_ok() or self.headers.get("X-Relay-Token") != app.token:
                return self._send(403, {"error": "forbidden"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                path = urlparse(self.path).path
                parts = path.strip("/").split("/")
                if len(parts) == 4 and parts[1] == "meetings" and parts[3] == "upload":     # raw file body
                    from urllib.parse import unquote
                    from .meeting import MAX_FILE_BYTES
                    if n > MAX_FILE_BYTES:
                        raise UserError("file_too_large", "files up to 50 MB")
                    return self._send(200, app.meetings.save_file(parts[2], unquote(self.headers.get("X-File-Name") or ""),
                                                                  self.rfile.read(n)))
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
                return self._send(200, app.post(urlparse(self.path).path, body))
            except (Refused, ValueError, OSError, KeyError, TypeError) as error:
                return self._send(400, {"error": str(error), "code": getattr(error, "code", None) or str(error)})

    return H


class Server(ThreadingHTTPServer):
    """On Windows, SO_REUSEADDR lets a SECOND process bind the same port (two consoles on one
    port: an old page talking to a new process, or the reverse). Exclusive binding instead."""
    allow_reuse_address = sys.platform != "win32"
    daemon_threads = True

    def server_bind(self):
        if sys.platform == "win32":
            import socket
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def _port_free_or_resolved(data_dir, port, ask):
    """True when the port can be used; "running" when this same build and data folder already
    serve it. An Agent Relay of another build or data folder on the port is stopped only after
    the user agrees, and only if its command line is relay_app; anything else on the port is
    never touched."""
    kind, info = instance.probe(port)
    if kind == "none":
        return True
    url = "http://127.0.0.1:%d/" % port
    if kind == "other":
        print("Port %d is used by another application (not Agent Relay). It is left running.\n"
              "Start Agent Relay on another port: python -m relay_app --port 8771" % port)
        return False
    me = instance.build_info(data_dir)
    if kind == "relay" and info.get("build") == me["build"] and info.get("data_dir") == me["data_dir"]:
        print("Agent Relay (this version) is already running: " + url)
        return "running"
    pid = instance.listener_pid(port) or info.get("pid")
    cmd = instance.command_line(pid)
    print("Another Agent Relay is running on port %d: version %s, data folder %s, process %s."
          % (port, info.get("sha"), info.get("data_dir") or "unknown", pid or "unknown"))
    if not (pid and instance.is_relay(cmd)):
        print("It could not be identified safely as an Agent Relay process; nothing is stopped.\n"
              "Close its console window, then start again.")
        return False
    if not ask("Stop it and start this version (%s)? Meetings and Chrome pages are kept. [y/N] " % me["sha"]):
        return False
    instance.stop(pid)
    if not instance.wait_free(port):
        print("The old Agent Relay did not stop; nothing else was changed.")
        return False
    return True


def serve(data_dir, port=8770, open_browser=True, node="node", ask=None):
    """Returns 0 when the console ran (or this version is already running), 1 otherwise."""
    url = "http://127.0.0.1:%d/" % port
    ask = ask or (lambda q: sys.stdin.isatty() and input(q).strip().lower() in ("y", "yes", "j", "是"))
    ok = _port_free_or_resolved(os.path.abspath(data_dir), port, ask)
    if ok == "running":
        if open_browser:
            webbrowser.open(url)
        return 0
    if not ok:
        return 1
    # one console per data folder: a second instance would run a second router on the same
    # meetings (double sends) and pause the first one's meetings at start-up
    os.makedirs(data_dir, exist_ok=True)
    from locking import FileLock                      # Candidate 8 OS-held lock (msvcrt / flock)
    lock = FileLock(os.path.join(data_dir, "console.lock"), timeout=1)
    try:
        lock.__enter__()
    except TimeoutError:
        print("Agent Relay is already running for this data folder (on another port?). Close it first.")
        return 1
    try:
        srv = Server(("127.0.0.1", port), None)
    except OSError as error:
        lock.release()
        print("Port %d cannot be used: %s" % (port, error))
        return 1
    app = App(data_dir, node)
    srv.RequestHandlerClass = make_handler(app, port)
    storage.write_json(os.path.join(data_dir, "console.json"), dict(app.build, port=port))
    print("Agent Relay console %s (%s): %s" % (app.build["sha"], app.build["build"], url))
    threading.Thread(target=app.auto_connect, daemon=True).start()   # daily use: reconnect by itself
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.meetings._stop_thread()
        app.browser.disconnect()
        lock.release()
    return 0
