"""Optional browser transport for the existing Adapter, using the official
ChromeDevTools/chrome-devtools-mcp server (pinned 1.15.0) instead of the Agent Relay
extension + Native Host + service worker.

It implements the same two hooks the Native Host path uses, so transport/adapter.py,
orchestrator/run.py and file_log.py run UNCHANGED on top of it:
    Adapter._write_command(cmd)          -> McpTransport.write
    Adapter._wait_outbox(nonce, timeout) -> McpTransport.wait
and answers with the same envelopes the extension sends (send_result, read_result,
health_result). Everything above the transport (send transaction, reply binding,
one consumption, project-wide recovery gate, project lock, round cap, ledger) is
Candidate 8 code, reused as is.

Scope limits (the transport's own authorization):
- only the pages whose URL is EXACTLY one of the chat URLs the user configured;
  zero or several matching tabs -> refused, never guessed;
- only three MCP tools: list_pages, evaluate_script (the fixed scripts in
  page_scripts.py, whose only argument is the relay's own text) and type_text.
  No snapshots, screenshots, network, console, navigation, cookies or storage;
- page titles and URLs of other tabs (part of the list_pages answer) are never
  stored or returned.
"""
import hashlib
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "rc15-devtools"))
from devtools_probe import StdioClient, negotiate, discover_tools  # noqa: E402  (reused)
from devtools_diagnostics import parse_pages  # noqa: E402  (reused)
import page_scripts  # noqa: E402

ALLOWED_TOOLS = frozenset(("list_pages", "evaluate_script", "type_text"))
MCP_VERSION = "1.15.0"


class TransportRefused(Exception):
    pass


def _text(result):
    return "\n".join(c.get("text", "") for c in result.get("content") or []
                     if isinstance(c, dict) and c.get("type") == "text")


def _json_of(text):
    m = re.search(r"```json\s*(.*?)\s*```", text, re.S)
    return json.loads(m.group(1) if m else text)


class McpTransport:
    def __init__(self, client, chats, ledger_path, file_log, send_confirm_s=15.0, stable_s=1.5):
        """client: an MCP stdio client (devtools_probe.StdioClient); chats: {site: exact chat URL}."""
        self.client, self.chats = client, dict(chats)
        self.ledger_path, self.file_log = ledger_path, file_log
        self.send_confirm_s, self.stable_s = send_confirm_s, stable_s
        self.pending = {}
        self.calls = []                    # (tool, site) audit of every MCP call, content-free

    @classmethod
    def start(cls, node, entry, connect, chats, ledger_path, file_log, **kw):
        """connect: ('autoConnect',) for the user's daily Chrome (Chrome 144+, remote debugging
        enabled by the user in chrome://inspect/#remote-debugging, every connection approved
        in Chrome's dialog), or ('browserUrl', url) for a test browser."""
        flags = ["--no-usage-statistics", "--no-performance-crux"]
        flags += ["--autoConnect"] if connect[0] == "autoConnect" else ["--browserUrl=" + connect[1]]
        client = StdioClient(node, entry, 60, tuple(flags))
        negotiate(client)
        missing = ALLOWED_TOOLS - set(discover_tools(client))
        if missing:
            raise TransportRefused("mcp_tools_missing:" + ",".join(sorted(missing)))
        return cls(client, chats, ledger_path, file_log, **kw)

    # -- MCP calls (allowlisted) ---------------------------------------------------
    def _call(self, tool, args, site):
        if tool not in ALLOWED_TOOLS:
            raise TransportRefused("tool_not_allowed:" + tool)
        self.calls.append((tool, site))
        res = self.client.request("tools/call", {"name": tool, "arguments": args})
        if res.get("isError"):
            raise TransportRefused("mcp_tool_error:" + tool)
        return _text(res)

    def page_id(self, site):
        url = self.chats.get(site)
        if not url:
            raise TransportRefused("site_not_configured")
        pages, _ = parse_pages(self._call("list_pages", {}, site))
        ids = [pid for pid, page_url in pages if page_url == url]
        if len(ids) != 1:
            raise TransportRefused("chat_tab_not_found" if not ids else "chat_tab_ambiguous")
        return ids[0]

    def script(self, site, fn, *args):
        pid = self.page_id(site)
        out = self._call("evaluate_script", {"pageId": pid, "function": fn(site),
                                             "args": list(args)}, site)
        return pid, _json_of(out)

    # -- the Adapter hooks ---------------------------------------------------------
    def write(self, cmd):
        self.pending[cmd["nonce"]] = cmd

    def wait(self, nonce, timeout):
        cmd = self.pending.pop(nonce)
        site = cmd["site"]
        try:
            env = getattr(self, "_" + cmd["type"])(cmd)
        except TransportRefused as error:
            env = {"ok": False, "found": False, "error": str(error)}
        env.update(type=cmd["type"] + "_result", nonce=nonce)
        env.setdefault("origin", self._origin(site))
        return {"direction": "extension_to_coordinator", "envelope": env}

    def _origin(self, site):
        m = re.match(r"^(https?://[^/]+)", self.chats.get(site, ""))
        return m.group(1) if m else None

    def _health(self, cmd):
        _, st = self.script(cmd["site"], page_scripts.probe)
        return st

    def _send(self, cmd):
        site, text = cmd["site"], cmd["text"]
        # Before anything is typed a refusal is DEFINITELY not sent; error codes the unchanged
        # Adapter already classifies that way (DEFINITELY_NOT_SENT / NOT_SENT_PREFIXES).
        try:
            pid, st = self.script(site, page_scripts.focus)
        except TransportRefused as error:
            return {"ok": False, "error": "no_tab_for_site:" + str(error), "delivery": "not_sent"}
        if not st.get("ok"):
            return {"ok": False, "error": "composer_or_send_button_missing", "detail": st.get("error"),
                    "delivery": "not_sent"}
        before = st["user_turns"]
        self._call("type_text", {"pageId": pid, "text": text, "submitKey": "Enter"}, site)
        deadline = time.monotonic() + self.send_confirm_s
        while time.monotonic() < deadline:
            _, now = self.script(site, page_scripts.state)
            if now["user_turns"] > before and now["last_user"] == text.strip():
                return {"ok": True, "delivery": "message_sent", "message_id": "mcp-" + cmd["nonce"]}
            time.sleep(0.5)
        # typed, maybe submitted: never guess (UNCERTAIN, never resent automatically)
        return {"ok": True, "delivery": "uncertain", "error": "send_unconfirmed"}

    def _read_latest(self, cmd):
        site = cmd["site"]
        _, a = self.script(site, page_scripts.state)
        if not a.get("reply"):
            return {"found": False}
        time.sleep(self.stable_s)
        _, b = self.script(site, page_scripts.state)
        if not b.get("reply"):
            return {"found": False}
        # The reply is bound to the transaction whose text is the page's last user turn: the
        # project's latest send on this site, and only if that send's content hash matches.
        intents = [r for r in self.file_log.read_records(self.ledger_path)
                   if r.get("kind") == "send_intent" and r.get("site") == site
                   and r.get("project_id") == cmd.get("session_id")]
        reply_to = None
        if intents and b["last_user"] is not None and hashlib.sha256(
                b["last_user"].encode("utf-8")).hexdigest() == hashlib.sha256(
                (self._sent_text(intents[-1]) or "").encode("utf-8")).hexdigest():
            reply_to = intents[-1]["nonce"]
        streaming = bool(a["streaming"] or b["streaming"] or a["reply"] != b["reply"])
        return {"found": True, "content": b["reply"], "streaming": streaming,
                "reply_to_nonce": reply_to, "strategy": "mcp_evaluate_script"}

    def _sent_text(self, intent):
        """The text of a send, from its "sent" message (the ledger keeps only a hash in the
        intent); matched by hash so a page whose last user turn is not that text never binds."""
        for rec in self.file_log.read_records(self.ledger_path):
            if rec.get("kind") == "message" and rec.get("send_nonce") == intent["nonce"]:
                return rec.get("content", "").strip()
        return None

    def close(self):
        self.client.close()
