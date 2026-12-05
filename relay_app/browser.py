"""Browser transport over the official Chrome DevTools MCP server (pinned 1.15.0).

Reused as is: the MCP server (page targeting, CDP, input, lifecycle), the RC15 MCP stdio
client and page-list parser (experimental/rc15-devtools), and the Candidate 8 Adapter
contract: this class answers Adapter._write_command / _wait_outbox with the same
envelopes the old extension sent, so the Adapter's send transaction, reply binding,
one consumption and recovery gate run unchanged on top.

Scope (enforced here; the MCP connection itself can reach every tab):
- only tabs whose URL is EXACTLY a bound agent's chat URL; zero or several -> refused;
- only the tools in ALLOWED_TOOLS, and evaluate_script only with platforms.py scripts;
- the tab list is filtered to known AI platform hosts before it is shown; titles and
  other URLs are never stored.
"""
import json
import os
import re
import sys
import threading
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "experimental", "rc15-devtools"))
from devtools_probe import StdioClient, negotiate, discover_tools, ProbeError  # noqa: E402
from devtools_diagnostics import parse_pages  # noqa: E402

from . import platforms as P  # noqa: E402

ALLOWED_TOOLS = frozenset(("list_pages", "evaluate_script", "press_key", "type_text"))
MCP_VERSION = "1.15.0"


class Refused(Exception):
    pass


def norm(text):
    return re.sub(r"\s+", " ", text or "").strip()


def _text(result):
    return "\n".join(c.get("text", "") for c in result.get("content") or []
                     if isinstance(c, dict) and c.get("type") == "text")


def _json_of(text):
    m = re.search(r"```json\s*(.*?)\s*```", text, re.S)
    return json.loads(m.group(1) if m else text)


def find_entry(data_dir):
    """The pinned chrome-devtools-mcp entry installed by start.bat / start.sh."""
    for base in (os.path.join(REPO, "relay_app", "node_modules"), os.path.join(data_dir or "", "node_modules")):
        p = os.path.join(base, "chrome-devtools-mcp", "out", "Default", "gen", "src", "bin", "chrome-devtools-mcp.js")
        if os.path.isfile(p):
            return p
    return os.environ.get("CHROME_DEVTOOLS_MCP_ENTRY")


class Browser:
    def __init__(self, agents, platforms, ledger_path, file_log, send_confirm_s=20.0, stable_s=2.0):
        """agents(): {agent_id: agent dict with 'url' and 'platform'} (live view of the registry)."""
        self.agents, self.platforms = agents, platforms
        self.ledger_path, self.file_log = ledger_path, file_log
        self.send_confirm_s, self.stable_s = send_confirm_s, stable_s
        self.client, self.mode, self.error = None, None, None
        self.pending, self.calls = {}, []
        self._lock = threading.RLock()

    # -- connection ------------------------------------------------------------------
    def connect(self, node, entry, connect):
        """connect: 'autoConnect' (the user's daily Chrome, Chrome 144+, remote debugging enabled
        by the user in chrome://inspect/#remote-debugging and the connection allowed in Chrome's
        dialog) or 'http://127.0.0.1:<port>' (a test browser)."""
        with self._lock:
            self.disconnect()
            if not entry or not os.path.isfile(entry):
                raise Refused("chrome-devtools-mcp not installed (run start.bat / start.sh)")
            flags = ["--no-usage-statistics", "--no-performance-crux"]
            flags += ["--autoConnect"] if connect == "autoConnect" else ["--browserUrl=" + connect]
            client = StdioClient(node, entry, 120, tuple(flags))
            try:
                negotiate(client)
                missing = ALLOWED_TOOLS - set(discover_tools(client))
                if missing:
                    raise Refused("mcp tools missing: " + ", ".join(sorted(missing)))
                self.client, self.mode = client, connect
                self._call("list_pages", {}, None)        # proves Chrome accepted the connection
            except (ProbeError, Refused) as error:
                self.client = None
                try:
                    client.close()
                except Exception:
                    pass
                self.error = str(error)
                raise Refused(str(error)) from None
            self.error = None

    def disconnect(self):
        with self._lock:
            if self.client is not None:
                try:
                    self.client.close()
                except Exception:
                    pass
            self.client, self.mode = None, None

    def connected(self):
        return self.client is not None and self.client.alive()

    # -- allowlisted MCP calls -------------------------------------------------------
    def _call(self, tool, args, agent_id):
        if tool not in ALLOWED_TOOLS:
            raise Refused("tool_not_allowed:" + tool)
        with self._lock:
            if not self.connected():
                raise Refused("browser_not_connected")
            self.calls.append((tool, agent_id))
            try:
                res = self.client.request("tools/call", {"name": tool, "arguments": args})
            except ProbeError as error:
                raise Refused("mcp_" + str(error)) from None
        if res.get("isError"):
            raise Refused("mcp_tool_error:%s:%s" % (tool, _text(res)[:160].replace("\n", " ")))
        return _text(res)

    def pages(self):
        pages, _ = parse_pages(self._call("list_pages", {}, None))
        return pages

    def bindable_tabs(self):
        """Open tabs on known AI platforms only (other tabs are not shown or stored)."""
        out = []
        for _, url in self.pages():
            key = P.platform_for_url(self.platforms, url)
            if key:
                out.append({"url": url, "platform": key})
        return out

    def _agent(self, agent_id):
        a = self.agents().get(agent_id)
        if not a:
            raise Refused("agent_not_found")
        cfg = self.platforms.get(a["platform"])
        if not cfg:
            raise Refused("platform_not_configured")
        return a, cfg

    def page_id(self, agent_id):
        a, _ = self._agent(agent_id)
        ids = [pid for pid, url in self.pages() if url == a["url"]]
        if len(ids) != 1:
            raise Refused("chat_tab_not_found" if not ids else "chat_tab_ambiguous")
        return ids[0]

    def script(self, agent_id, fn, arg=None):
        _, cfg = self._agent(agent_id)
        pid = self.page_id(agent_id)
        out = self._call("evaluate_script", {"pageId": pid, "function": fn(cfg, arg)}, agent_id)
        return pid, _json_of(out)

    # -- Adapter hooks (same envelopes as the Candidate 8 extension) ------------------
    def write(self, cmd):
        self.pending[cmd["nonce"]] = cmd

    def wait(self, nonce, timeout):
        cmd = self.pending.pop(nonce)
        try:
            env = getattr(self, "_" + cmd["type"])(cmd)
        except Refused as error:
            env = {"ok": False, "found": False, "error": str(error)}
        env.update(type=cmd["type"] + "_result", nonce=nonce)
        a = self.agents().get(cmd["site"]) or {}
        m = re.match(r"^(https?://[^/]+)", a.get("url", ""))
        env.setdefault("origin", m.group(1) if m else None)
        return {"direction": "extension_to_coordinator", "envelope": env}

    def _health(self, cmd):
        return self.script(cmd["site"], P.probe)[1]

    def _send(self, cmd):
        agent_id, text = cmd["site"], cmd["text"]
        try:                                   # nothing typed yet: a refusal is definitely not sent
            pid, st = self.script(agent_id, P.insert, text)
        except Refused as error:
            return {"ok": False, "error": "no_tab_for_site:" + str(error), "delivery": "not_sent"}
        if not st.get("ok"):
            return {"ok": False, "error": "composer_or_send_button_missing", "detail": st.get("error"),
                    "delivery": "not_sent"}
        before = st["user_turns"]
        try:
            self._call("press_key", {"pageId": pid, "key": "Enter"}, agent_id)
        except Refused:
            return {"ok": True, "delivery": "uncertain", "error": "submit_unconfirmed"}
        deadline = time.monotonic() + self.send_confirm_s
        while time.monotonic() < deadline:
            try:
                _, now = self.script(agent_id, P.state)
            except Refused:
                break
            if now["user_turns"] > before and norm(now["last_user"]) == norm(text):
                return {"ok": True, "delivery": "message_sent", "message_id": "mcp-" + cmd["nonce"]}
            time.sleep(0.5)
        return {"ok": True, "delivery": "uncertain", "error": "send_unconfirmed"}   # never resent automatically

    def _read_latest(self, cmd):
        agent_id = cmd["site"]
        _, a = self.script(agent_id, P.state)
        if not a.get("reply"):
            return {"found": False}
        time.sleep(self.stable_s)
        _, b = self.script(agent_id, P.state)
        if not b.get("reply"):
            return {"found": False}
        # bound to our send only if the page's last user turn is exactly the text we sent
        reply_to = None
        sends = [r for r in self.file_log.read_records(self.ledger_path)
                 if r.get("kind") == "message" and r.get("status") == "sent" and r.get("project_id") == cmd.get("session_id")
                 and r.get("recipient") == agent_id]
        if sends and norm(b["last_user"]) == norm(sends[-1].get("content")):
            reply_to = sends[-1].get("send_nonce")
        streaming = bool(a["streaming"] or b["streaming"] or a["reply"] != b["reply"])
        return {"found": True, "content": b["reply"], "streaming": streaming, "reply_to_nonce": reply_to,
                "strategy": "mcp_evaluate_script"}
