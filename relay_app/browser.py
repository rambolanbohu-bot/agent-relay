"""Browser transport over the official Chrome DevTools MCP server (pinned 1.15.0).

Reused as is: the MCP server (page targeting, CDP, input, lifecycle), the RC15 MCP stdio
client and page-list parser (experimental/rc15-devtools), and the Candidate 8 Adapter
contract: this class answers Adapter._write_command / _wait_outbox with the same
envelopes the old extension sent, so the Adapter's send transaction, reply binding,
one consumption and recovery gate run unchanged on top.

Scope (enforced here; the MCP connection itself can reach every tab):
- only tabs whose URL is EXACTLY a bound agent's chat URL; zero or several -> refused;
- only the tools in ALLOWED_TOOLS, and evaluate_script only with platforms.py scripts;
- new_page only through open_page(): a background tab with the agent's own platform's
  new-chat URL or a conversation URL of that platform (V2 meeting sessions);
- take_snapshot / upload_file only through attach(): the bound chat's file input, made
  reachable for one upload; the snapshot text is parsed in memory and never stored;
- background by design: no page selection or bring-to-front calls, no OS input. press_key and
  upload_file are CDP events to one tab; the MCP server emulates focus for that tab, so
  the user's mouse, keyboard, foreground window and active tab are not touched;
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

ALLOWED_TOOLS = frozenset(("list_pages", "evaluate_script", "press_key", "type_text", "new_page", "take_snapshot",
                           "upload_file"))
# Never used: they would raise or focus a window / tab the user is working in.
FOREGROUND_TOOLS = frozenset(("select_page", "click", "hover", "drag", "fill", "fill_form", "navigate_page"))
MCP_VERSION = "1.15.0"
# page scripts that only read (safe to run again); everything else changes the page
READ_ONLY_SCRIPTS = frozenset((P.state, P.probe, P.upload_state, P.composer_snapshot, P.inspect))


class Refused(Exception):
    pass


def _trace(error):
    """Sanitized traceback: type, message (home folder shortened), last frames as file:line in function."""
    import traceback
    home = os.path.expanduser("~")
    frames = ["%s:%d in %s" % (os.path.basename(f.filename), f.lineno, f.name)
              for f in traceback.extract_tb(error.__traceback__)[-8:]]
    return {"error": ("%s: %s" % (type(error).__name__, error)).replace(home, "~")[:300], "frames": frames}


def norm(text):
    return re.sub(r"\s+", " ", text or "").strip()


_INVISIBLE = re.compile("[\u200b-\u200d\u2060\ufeff]")
MIN_PREFIX = 80


def norm2(text):
    """The page scripts' nrm(): Unicode NFC, invisible characters removed, non-breaking spaces as
    spaces, whitespace collapsed."""
    import unicodedata
    return norm(_INVISIBLE.sub("", unicodedata.normalize("NFC", text or "").replace("\u00a0", " ")))


_MARK = re.compile(r"^\s*(?:[-*+\u2022]\s+|\d+[.)]\s+|>\s?|#{1,6}\s+)")


def loose(text):
    """The page scripts' loose(): what a rich-text editor keeps of Markdown (list, quote, heading,
    emphasis and code marks dropped), whitespace removed; every other character must match."""
    import unicodedata
    t = _INVISIBLE.sub("", unicodedata.normalize("NFC", text or "").replace("\u00a0", " "))
    t = "\n".join(_MARK.sub("", line) for line in re.split(r"\r?\n", t))
    return re.sub(r"\s+", "", re.sub(r"[`*_~]", "", t))


def matches(page_text, ours):
    """How the chat's user message matches the text Agent Relay sent: "exact" (same after
    whitespace normalisation), "compact" (same ignoring all whitespace: line breaks or list
    formatting rendered differently), "prefix" (the page shows a shortened bubble: at least
    MIN_PREFIX characters, all of them the start of our text), or None."""
    a, b = norm2(page_text), norm2(ours)
    if not a or not b:
        return None
    if a == b:
        return "exact"
    if re.sub(r"\s+", "", a) == re.sub(r"\s+", "", b):
        return "compact"
    if loose(page_text) and loose(page_text) == loose(ours):
        return "loose"
    cut = re.sub(r"[\s.…]+$", "", a)
    if len(cut) >= MIN_PREFIX and len(cut) < len(b) and b.startswith(cut):
        return "prefix"
    return None


def strong(how):
    return how in ("exact", "compact")


def is_ours(page_text, ours, turns=None, expect_turns=None):
    """matches() with the safety rule: a "prefix" match (a shortened bubble) is NEVER enough on
    its own. It counts only together with independent position evidence: the chat's user-turn
    count is exactly the one this send transaction produced (expect_turns), on the bound tab."""
    how = matches(page_text, ours)
    if strong(how):
        return how
    if how in ("prefix", "loose") and expect_turns is not None and turns == expect_turns:
        return how + "+position"
    return None


def P_loose_hash(text):
    return fnv(loose(text))


def fnv(text):
    """The page scripts' FNV-1a hash over UTF-16 code units (content-free comparisons)."""
    h = 0x811c9dc5
    data = text.encode("utf-16-le")
    for i in range(0, len(data), 2):
        h ^= data[i] | (data[i + 1] << 8)
        h = (h * 16777619) & 0xffffffff
    return "%x" % h


def _text(result):
    return "\n".join(c.get("text", "") for c in result.get("content") or []
                     if isinstance(c, dict) and c.get("type") == "text")


class PageAnswerError(ValueError):
    """The page's answer could not be read as JSON. Carries only content-free facts."""

    def __init__(self, kind, length, pos=None):
        super().__init__("page_answer_unreadable:%s:len=%d:pos=%s" % (kind, length, pos))
        self.kind, self.length, self.pos = kind, length, pos


_EVAL_MARK = "Script ran on page and returned:"
_FENCE = "```json"


def _json_of(text):
    """The value evaluate_script returned. chrome-devtools-mcp prints it as ONE line of
    JSON.stringify output between ```json and ``` (tools/script.js performEvaluation), but that
    JSON may itself contain ``` (Markdown code fences in chat text) and the response may continue
    with other sections (console messages). So the value is decoded from the start of the fence
    with raw_decode - exactly one JSON value, whatever follows - never by searching for the
    closing fence (that cut answers holding ``` short: "Unterminated string")."""
    text = text or ""
    i = text.find(_EVAL_MARK)
    j = text.find(_FENCE, i if i >= 0 else 0)
    start = j + len(_FENCE) if j >= 0 else 0
    body = text[start:].lstrip()
    if body.startswith("undefined"):
        raise PageAnswerError("undefined", len(text))
    try:
        value, _ = json.JSONDecoder().raw_decode(body)
    except ValueError as error:
        raise PageAnswerError("truncated" if j >= 0 else "no_fence", len(text), getattr(error, "pos", None)) from None
    return value


def find_entry(data_dir):
    """The pinned chrome-devtools-mcp entry installed by start.bat / start.sh."""
    for base in (os.path.join(REPO, "relay_app", "node_modules"), os.path.join(data_dir or "", "node_modules")):
        p = os.path.join(base, "chrome-devtools-mcp", "out", "Default", "gen", "src", "bin", "chrome-devtools-mcp.js")
        if os.path.isfile(p):
            return p
    return os.environ.get("CHROME_DEVTOOLS_MCP_ENTRY")


class Browser:
    def __init__(self, agents, platforms, ledger_path, file_log, send_confirm_s=20.0, stable_s=2.0,
                 rebind=None):
        """agents(): {agent_id: agent dict with 'url' and 'platform'} (live view of the registry);
        rebind(agent_id, new_url): persists a verified new-chat -> conversation URL change."""
        self.agents, self.platforms, self.rebind = agents, platforms, rebind
        self.first_transitions = {}
        self.pins, self.events = {}, []          # agent_id -> MCP page id of its tab (this connection)
        self.ledger_path, self.file_log = ledger_path, file_log
        self.send_confirm_s, self.stable_s = send_confirm_s, stable_s
        self.client, self.mode, self.error = None, None, None
        self.pending, self.calls = {}, []
        self._lock = threading.RLock()
        # P0-03 diagnostics: record when one of OUR tool calls makes a tab visible (= the tab
        # became the active tab of a visible window). Off by default; RELAY_FOCUS_AUDIT=1.
        self.focus_audit = os.environ.get("RELAY_FOCUS_AUDIT") == "1"
        self.focus_log, self._vis = [], {}
        # how a message is submitted: "enter" (CDP key event, RC14-validated default) or
        # "click" (the page's own send button clicked from page JavaScript: no CDP input at all)
        self.submit_mode = os.environ.get("RELAY_SUBMIT_MODE") or "enter"
        self.last_submit, self.last_completion, self.completion_log = {}, {}, []
        self.delivery_log = []
        self._stage, self.error_log, self.parse_log = {}, [], []
        self._stable, self.extra_stable_s = {}, 4.0
        self.last_fill, self.drafts, self.drafts_path = {}, [], None
        self.submit_wait_s = 15.0
        self.js_attach_max, self.last_attach = 8 * 1024 * 1024, {}
        self._pre = {}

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
            self.first_transitions.clear()
            self.pins = {}                       # page ids belong to one MCP connection

    def connected(self):
        return self.client is not None and self.client.alive()

    # -- allowlisted MCP calls -------------------------------------------------------
    _VIS = "() => ({v: document.visibilityState, f: document.hasFocus()})"

    def _visibility(self, pid):
        try:
            res = self.client.request("tools/call", {"name": "evaluate_script",
                                                     "arguments": {"pageId": pid, "function": self._VIS}})
            return _json_of(_text(res)).get("v")
        except Exception:
            return None

    def _call(self, tool, args, agent_id):
        if tool not in ALLOWED_TOOLS:
            raise Refused("tool_not_allowed:" + tool)
        pid = args.get("pageId")
        if self.focus_audit and pid is not None and self.connected():
            with self._lock:
                before = self._vis.get(pid) or self._visibility(pid)
                out = self._call_raw(tool, args, agent_id)
                after = self._visibility(pid)
                self._vis[pid] = after
                if before != after:
                    self.focus_log.append({"t": time.time(), "tool": tool, "agent": agent_id, "page": pid,
                                           "from": before, "to": after})
                    self.focus_log = self.focus_log[-200:]
                return out
        if self.focus_audit and tool == "new_page":
            with self._lock:
                out = self._call_raw(tool, args, agent_id)
                self.focus_log.append({"t": time.time(), "tool": tool, "agent": agent_id, "page": None,
                                       "note": "new tab opened (background=%s)" % args.get("background")})
                return out
        return self._call_raw(tool, args, agent_id)

    def _call_raw(self, tool, args, agent_id):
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
        bound = {a["url"]: aid for aid, a in self.agents().items()}
        pinned = {pid: aid for aid, pid in self.pins.items()}
        out = []
        for pid, url in self.pages():
            key = P.platform_for_url(self.platforms, url)
            if key and P.classify(self.platforms[key], url):
                out.append({"page": pid, "url": url, "platform": key, "new_chat": P.classify(self.platforms[key], url) == "new",
                            "bound_to": pinned.get(pid) or bound.get(url)})
        return out

    def pin(self, agent_id, page):
        """Bind an agent to the exact tab the user picked (needed for new-chat pages, whose URL changes)."""
        a, _ = self._agent(agent_id)
        if dict(self.pages()).get(page) != a["url"]:
            raise Refused("chat_tab_not_found")
        for other, pid in list(self.pins.items()):
            if pid == page and other != agent_id:
                raise Refused("tab_bound_to_another_agent")
        self.first_transitions.pop(agent_id, None)
        self.pins[agent_id] = page

    def unpin(self, agent_id):
        self.pins.pop(agent_id, None)
        self.first_transitions.pop(agent_id, None)

    def open_page(self, agent_id, url):
        """Open one background tab for an agent (a fresh chat, or a meeting's saved chat) and
        pin it. Only URLs of the agent's own platform that are a new-chat or a conversation
        page are accepted. Returns (page id, the URL the tab shows after loading)."""
        a, cfg = self._agent(agent_id)
        if P.platform_for_url(self.platforms, url) != a["platform"] or P.classify(cfg, url) is None:
            raise Refused("url_not_allowed")
        with self._lock:
            before = dict(self.pages())
            self._call("new_page", {"url": url, "background": True}, agent_id)
            after = dict(self.pages())
        new = [pid for pid in after if pid not in before]
        if len(new) != 1:
            raise Refused("new_page_not_found")
        for other, pid in list(self.pins.items()):
            if pid == new[0] and other != agent_id:
                self.pins.pop(other)
        self.first_transitions.pop(agent_id, None)
        self.pins[agent_id] = new[0]
        if self.focus_audit:
            self.focus_log.append({"t": time.time(), "tool": "new_page", "agent": agent_id, "page": new[0],
                                   "to": self._visibility(new[0])})
        return new[0], after[new[0]]

    def probe(self, agent_id):
        return self.script(agent_id, P.probe)[1]

    def attach(self, agent_id, path, wait_s=60, convert=None):
        """Upload one local file into the bound chat's message box. Checked first: the file exists,
        is not empty, and its content matches its type (PNG / JPG / GIF / WEBP / PDF signatures).
        Files up to JS_ATTACH_MAX are given to the page like a user's choice or drop (attach_file);
        larger ones use MCP upload_file on the chat's own file input. Success needs page evidence:
        the file name or a new preview in the message-box area and no upload in progress. Returns
        None on success, else the reason; no file dialog, no OS input."""
        _, cfg = self._agent(agent_id)
        if not os.path.isfile(path):
            return "file_missing"
        size = os.path.getsize(path)
        if not size:
            return "file_empty"
        import base64
        import mimetypes
        name = os.path.basename(path).split("_", 1)[-1] if re.match(r"^F[0-9a-f]{8}_", os.path.basename(path)) \
            else os.path.basename(path)
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        with open(path, "rb") as f:
            head = f.read(16)
        ext = os.path.splitext(name.lower())[1]
        mime = {".avif": "image/avif", ".heic": "image/heic", ".heif": "image/heif"}.get(ext, mime)
        sig = {"image/png": b"\x89PNG", "image/jpeg": b"\xff\xd8\xff", "image/gif": b"GIF8", "application/pdf": b"%PDF"}
        if mime in sig and not head.startswith(sig[mime]):
            return "file_content_does_not_match_type"
        if mime == "image/webp" and not (head[:4] == b"RIFF" and head[8:12] == b"WEBP"):
            return "file_content_does_not_match_type"
        if mime == "image/avif" and head[4:12] not in (b"ftypavif", b"ftypavis"):
            return "file_content_does_not_match_type"
        if size > self.js_attach_max and convert:
            return "too_large_to_convert"
        if size <= self.js_attach_max:
            with open(path, "rb") as f:
                data = base64.b64encode(f.read()).decode("ascii")
            with self._lock:
                try:
                    _, st = self.script(agent_id, P.attach_file, {"name": name, "type": mime, "data": data,
                                                                  "convert": convert})
                except Refused as error:
                    return "chat_tab_not_found:" + str(error)[:60]
            del data
            if not st.get("ok"):
                return st.get("error") or "attach_failed"
            shown_name = (st.get("converted") or {}).get("name") or name
            why = self._upload_evidence(agent_id, shown_name, st.get("base"), wait_s, st.get("via"))
            if st.get("converted"):
                self.last_attach.setdefault(agent_id, {})["converted"] = {k: st["converted"].get(k)
                                                                          for k in ("type", "size", "width", "height")}
            return why
        label = "agent-relay-upload-" + os.urandom(4).hex()
        with self._lock:
            pid, st = self.script(agent_id, P.expose_file_input, label)
            if not st.get("ok"):
                return st.get("error") or "file_input_not_found"
            try:
                snap = self._call("take_snapshot", {"pageId": pid}, agent_id)
                m = re.search(r"uid=(\S+)[^\n]*\"%s\"" % re.escape(label), snap)
                del snap                                     # page text is never kept
                if not m:
                    return "file_input_not_reachable"
                self._call("upload_file", {"pageId": pid, "uid": m.group(1), "filePaths": [os.path.abspath(path)]}, agent_id)
            except Refused as error:
                return "upload_failed:" + str(error)[:120]
            finally:
                try:
                    self.script(agent_id, P.hide_file_input, label)
                except Refused:
                    pass
        return self._upload_evidence(agent_id, name, None, wait_s, "upload_file")

    def _upload_evidence(self, agent_id, name, base, wait_s, via):
        """The page must SHOW the upload (file name or a new preview) and finish it (no progress
        indicator in two checks); a successful call alone is never proof."""
        deadline, done, st = time.monotonic() + wait_s, 0, {}
        time.sleep(1.0)
        while time.monotonic() < deadline:
            try:
                _, st = self.script(agent_id, P.upload_state, {"name": name, "base": base})
            except Refused:
                return "chat_tab_not_found"
            if st.get("error"):
                return "upload_rejected"
            shown = st.get("named") or st.get("more_previews") or st.get("more_removes")
            done = done + 1 if shown and not st.get("busy") else 0
            if done >= 2:
                self.last_attach[agent_id] = {"name_hash": fnv(name), "via": via, "named": st.get("named"),
                                              "previews": st.get("previews"), "removes": st.get("removes"),
                                              "region": st.get("region_tag"), "base": base, "t": time.time()}
                return None
            time.sleep(1)
        self.last_attach[agent_id] = {"name_hash": fnv(name), "via": via, "named": st.get("named"),
                                      "previews": st.get("previews"), "removes": st.get("removes"), "busy": st.get("busy"),
                                      "region": st.get("region_tag"), "base": base, "t": time.time()}
        return "upload_not_shown_on_page" if not (st.get("named") or st.get("more_previews") or st.get("more_removes")) \
            else "upload_timeout"

    def attach_recheck(self, agent_id, name, base):
        """Before a retry: is the earlier upload of this file already shown in the message box
        (compared with the baseline taken when it was given to the page)? Then it is NOT added
        again. Two checks in a row, no upload in progress."""
        ok = 0
        for _ in range(2):
            try:
                _, st = self.script(agent_id, P.upload_state, {"name": name, "base": base})
            except Refused:
                return False
            if (st.get("named") or st.get("more_previews") or st.get("more_removes")) and not st.get("busy") \
                    and not st.get("error"):
                ok += 1
            time.sleep(0.5)
        return ok == 2

    def _agent(self, agent_id):
        a = self.agents().get(agent_id)
        if not a:
            raise Refused("agent_not_found")
        cfg = self.platforms.get(a["platform"])
        if not cfg:
            raise Refused("platform_not_configured")
        return a, cfg

    def page_id(self, agent_id, expect=None):
        """The agent's tab. A new-chat page (e.g. https://chatgpt.com/) becomes a conversation
        URL after the first message; the binding follows it ONLY in the same tab (pinned page
        id), from a new-chat URL to a conversation URL on the same site that no other agent
        holds, and only when that tab's last user message is the text we sent (`expect`).
        Any other URL change is a chat switch: refused, never guessed."""
        a, cfg = self._agent(agent_id)
        pages = dict(self.pages())
        pin = self.pins.get(agent_id)
        if pin is not None and pin in pages:
            url = pages[pin]
            if url == a["url"]:
                return pin
            same_first_tab = self.first_transitions.get(agent_id) == pin
            if self._transition_ok(agent_id, a, cfg, url, same_first_tab):
                if expect is not None:
                    st = _json_of(self._call("evaluate_script", {"pageId": pin, "function": P.state(cfg)}, agent_id))
                    if (st.get("last_user") and is_ours(st["last_user"], expect, st.get("user_turns"), 1)
                            and (not same_first_tab or st.get("user_turns") == 1)):
                        old = a["url"]
                        if a["platform"] == "chatgpt" and P.classify(cfg, old) == "new":
                            self.first_transitions[agent_id] = pin
                        else:
                            self.first_transitions.pop(agent_id, None)
                        if self.rebind:
                            self.rebind(agent_id, url)
                        self.events.append({"t": time.time(), "agent": agent_id, "event": "chat_url_followed",
                                            "from": P.split_url(old)[1], "to": P.split_url(url)[1]})
                        return pin
                raise Refused("chat_url_changed_unverified")
            self.first_transitions.pop(agent_id, None)
            self.pins.pop(agent_id, None)        # this tab now shows another chat: never used
        ids = [pid for pid, url in pages.items() if url == a["url"]]
        if len(ids) != 1:
            raise Refused("chat_tab_not_found" if not ids else "chat_tab_ambiguous")
        if ids[0] in self.pins.values():
            raise Refused("tab_bound_to_another_agent")
        self.pins[agent_id] = ids[0]
        return ids[0]

    def _transition_ok(self, agent_id, a, cfg, url, same_first_tab=False):
        old_origin, _ = P.split_url(a["url"])
        new_origin, _ = P.split_url(url)
        old_kind = P.classify(cfg, a["url"])
        if (old_origin != new_origin or P.classify(cfg, url) != "chat"
                or not (old_kind == "new" or same_first_tab and old_kind == "chat")):
            return False
        return not any(o["url"] == url for aid, o in self.agents().items() if aid != agent_id)

    def _last_sent(self, agent_id, project_id):
        sends = [r for r in self.file_log.read_records(self.ledger_path)
                 if r.get("kind") == "message" and r.get("status") == "sent" and r.get("project_id") == project_id
                 and r.get("recipient") == agent_id]
        return sends[-1] if sends else None

    def script(self, agent_id, fn, arg=None, expect=None):
        """Run one page script. A READ-ONLY script whose answer cannot be read is run again (at
        most 2 more times); a script that types, clicks, uploads or clears is never re-run - its
        unreadable answer is reported to the caller (send: stage-based not-sent / uncertain)."""
        _, cfg = self._agent(agent_id)
        tries = 3 if fn in READ_ONLY_SCRIPTS else 1
        for n in range(tries):
            pid = self.page_id(agent_id, expect)
            out = self._call("evaluate_script", {"pageId": pid, "function": fn(cfg, arg)}, agent_id)
            try:
                return pid, _json_of(out)
            except PageAnswerError as error:
                self.parse_log = (self.parse_log + [{"t": time.time(), "agent": agent_id, "script": fn.__name__,
                                                     "kind": error.kind, "length": error.length, "pos": error.pos,
                                                     "try": n + 1, "retried": n + 1 < tries}])[-100:]
                if n + 1 >= tries:
                    raise
                time.sleep(0.3)

    # -- Adapter hooks (same envelopes as the Candidate 8 extension) ------------------
    def write(self, cmd):
        self.pending[cmd["nonce"]] = cmd

    def wait(self, nonce, timeout):
        cmd = self.pending.pop(nonce)
        self._stage[nonce] = "before_submit"
        try:
            env = getattr(self, "_" + cmd["type"])(cmd)
        except Refused as error:
            env = {"ok": False, "found": False, "error": str(error)}
        except Exception as error:                 # AR-FIX-001: e.g. an unreadable page answer
            stage = self._stage.get(nonce, "before_submit")
            self.error_log = (self.error_log + [dict(_trace(error), op=cmd["type"], stage=stage, agent=cmd["site"],
                                                     t=time.time())])[-50:]
            if cmd["type"] != "send":
                env = {"ok": False, "found": False, "error": "relay_internal_error:" + type(error).__name__}
            elif stage == "before_submit":         # nothing was submitted: definitely not sent
                env = {"ok": False, "delivery": "not_sent", "error": "relay_internal_error_before_submit",
                       "detail": type(error).__name__}
            else:                                  # submitted: only the background check may decide
                env = {"ok": True, "delivery": "uncertain", "error": "relay_internal_error_after_submit"}
        finally:
            self._stage.pop(nonce, None)
        env.update(type=cmd["type"] + "_result", nonce=nonce)
        a = self.agents().get(cmd["site"]) or {}
        m = re.match(r"^(https?://[^/]+)", a.get("url", ""))
        env.setdefault("origin", m.group(1) if m else None)
        return {"direction": "extension_to_coordinator", "envelope": env}

    def _health(self, cmd):
        return self.script(cmd["site"], P.probe)[1]

    def _send(self, cmd):
        agent_id, text = cmd["site"], cmd["text"]
        prev = self._last_sent(agent_id, cmd.get("session_id"))
        with self._lock:                       # insert + Enter are one step on the shared MCP connection
            # stages 1-3 in the page: check what the box holds, fill, verify (nothing submitted yet)
            own = [d["hash"] for d in self.drafts if d["agent"] == agent_id]
            try:
                pid, st = self.script(agent_id, P.insert, {"text": text, "own": own, "nonce": cmd["nonce"]},
                                      expect=prev and prev.get("content"))
            except Refused as error:
                return {"ok": False, "error": "no_tab_for_site:" + str(error), "delivery": "not_sent"}
            diag = {k: st.get(k) for k in ("stage", "method", "match", "composer_kind", "expected_len", "expected_hash",
                                           "actual_len", "actual_hash", "send_button", "composer_reason", "composer_pick",
                                           "composer_candidates", "composer_tag", "composer_id", "composer_testid",
                                           "dom_len", "visible_len", "editor_len")}
            self.last_fill[agent_id] = dict(diag, nonce=cmd["nonce"], ok=bool(st.get("ok")), error=st.get("error"),
                                            t=time.time())
            if not st.get("ok"):
                err = st.get("error") or ""
                if st.get("own_hash"):
                    # our own text stays in the box: remembered (with its meeting and transaction) so
                    # a later try may replace it, and only it; a user's draft is never in this list
                    self._remember_draft(agent_id, st["own_hash"], cmd)
                code = err if err.startswith("agent_unavailable:") or err in (
                    "unsupported_chat_page", "composer_has_other_text") else \
                    "send_button_disabled_streaming" if err in ("reply_in_progress", "composer_not_ready") \
                    else "composer_input_not_accepted" if err in ("composer_fill_mismatch", "composer_fill_empty",
                                                                  "composer_fill_not_visible", "editor_state_mismatch") \
                    else "composer_or_send_button_missing"
                self._delivery(agent_id, cmd["nonce"], "not_sent:%s:%s" % (st.get("stage") or "precheck", err), diag)
                return {"ok": False, "delivery": "not_sent", "detail": err, "error": code}   # nothing submitted
            self._delivery(agent_id, cmd["nonce"], "filled:%s" % st.get("stage"), diag)
            # the chat's newest user message BEFORE this submit: its id and hash (no content)
            self._pre[agent_id] = {"nonce": cmd["nonce"], "ids": [i for i in (st.get("user_ids") or []) if i],
                                   "last_id": st.get("last_user_id"), "last_hash": st.get("last_user_hash")}
            before = st["user_turns"]
            if self.submit_mode != "click":    # stage 4 (Enter mode): one CDP key event to this tab
                self.last_submit[agent_id] = {"nonce": cmd["nonce"], "method": "enter", "page": pid,
                                              "t": time.time(), "before": before}
                self._stage[cmd["nonce"]] = "submitted"
                try:
                    self._call("press_key", {"pageId": pid, "key": "Enter"}, agent_id)
                except Refused:
                    return {"ok": True, "delivery": "uncertain", "error": "submit_unconfirmed"}
        if self.submit_mode == "click":        # stage 4 (click mode): wait for the site's own button
            out = self._click_send(agent_id, cmd, text, pid, before)
            if out is not None:
                return out                     # not submitted: definitely not sent
        self._forget_draft(agent_id, P_loose_hash(text))   # submitted: only background checks decide now
        deadline, t0, timeline, refused = time.monotonic() + self.send_confirm_s, time.monotonic(), [], 0
        while time.monotonic() < deadline:
            try:                               # the page may be navigating (new chat -> conversation)
                _, now = self.script(agent_id, P.state, expect=text)
            except Refused as error:
                refused += 1
                self._sample(timeline, t0, {"page": "refused:" + str(error)[:40]})
                time.sleep(0.5)
                continue
            self._sample(timeline, t0, self._signals(now, text))
            how = self._new_ours(agent_id, now, text, before, cmd["nonce"])
            if how:
                self.last_submit[agent_id]["after"] = now["user_turns"]
                self.last_submit[agent_id].update(outcome="confirmed", timeline=timeline[-12:], match=how,
                                                  attach_seen=now.get("last_user_attachments"))
                self._delivery(agent_id, cmd["nonce"], "confirmed", how)
                return {"ok": True, "delivery": "message_sent", "message_id": "mcp-" + cmd["nonce"]}
            time.sleep(0.5)
        outcome = self._classify(timeline, text, before, refused)
        self.last_submit[agent_id].update(outcome=outcome, timeline=timeline[-12:])
        self._delivery(agent_id, cmd["nonce"], "unconfirmed_after_%ds" % self.send_confirm_s,
                       {"why": self._why_unconfirmed(agent_id, text, before), "outcome": outcome, "timeline": timeline[-12:]})
        return {"ok": True, "delivery": "uncertain", "error": "send_unconfirmed"}   # never resent automatically

    def _new_ours(self, agent_id, st, text, before, nonce):
        """Our message is in the chat as a NEW user message: the newest user message matches our
        text AND it is new compared with the state just before the submit - more user messages,
        a message id that was not there, or a different newest message than before. A count
        that drops (the page re-renders or unloads older messages) no longer hides a delivery;
        a generating reply alone never counts. Prefix / loose matches still need position
        evidence (exactly one more message, or a new message id)."""
        last = st.get("last_user")
        how = matches(last, text)
        if not how:
            return None
        pre = self._pre.get(agent_id) or {}
        if pre.get("nonce") != nonce:
            pre = {}
        turns = st.get("user_turns") or 0
        new_id = bool(st.get("last_user_id")) and bool(pre.get("ids") or pre.get("last_id")) and \
            st.get("last_user_id") not in (pre.get("ids") or []) and st.get("last_user_id") != pre.get("last_id")
        new_last = bool(pre.get("last_hash")) and fnv(norm2(last)) != pre.get("last_hash")
        if strong(how):
            if turns > before:
                return how
            if new_id or new_last:
                return how + "+new_message"
            return None
        if how in ("prefix", "loose") and (turns == before + 1 or new_id):
            return how + "+position"
        return None

    @staticmethod
    def _signals(st, text):
        """Content-free state of the chat after a submit: counts, lengths, hashes, button states."""
        comp, sig = st.get("completion") or {}, st.get("signals") or {}
        last = st.get("last_user") or ""
        return {"turns": st.get("user_turns"), "last_user_hash": fnv(norm2(last)) if last else None,
                "last_user_id_hash": fnv(st.get("last_user_id") or "") if st.get("last_user_id") else None,
                "composer_len": sig.get("composer_len"), "composer_holds_ours": st.get("composer_hash") == fnv(norm2(text)),
                "stop": comp.get("stop_active"), "generating": bool(comp.get("stop_active") or comp.get("busy")),
                "send": sig.get("send"), "voice": sig.get("voice"), "alert": sig.get("alert"), "path_hash": sig.get("path_hash")}

    @staticmethod
    def _sample(timeline, t0, sig):
        if not timeline or {k: v for k, v in timeline[-1].items() if k != "ms"} != sig:
            timeline.append(dict(sig, ms=int((time.monotonic() - t0) * 1000)))

    @staticmethod
    def _classify(timeline, text, before, refused):
        """After the confirmation window: "not_submitted" (our text still in the box, no new user
        message), "submitted_unconfirmed" (the box changed or emptied, no new message of ours),
        "page_abnormal" (an alert appeared, the page path changed, or the page could not be read).
        None of these is proof either way: the background check decides; nothing is re-sent here."""
        if not timeline:
            return "page_abnormal"
        last = timeline[-1]
        if refused or any(e.get("alert") for e in timeline) or len({e.get("path_hash") for e in timeline if "path_hash" in e}) > 1:
            return "page_abnormal"
        if last.get("composer_holds_ours") and (last.get("turns") or 0) <= before:
            return "not_submitted"
        return "submitted_unconfirmed"

    # -- Relay's own unsent drafts: persisted with their owner (meeting, transaction) ---------
    def load_drafts(self, path):
        self.drafts_path = path
        try:
            with open(path, encoding="utf-8") as f:
                self.drafts = [d for d in json.load(f) if time.time() - d.get("t", 0) < 7 * 86400]
        except (OSError, ValueError):
            self.drafts = []

    def _save_drafts(self):
        if self.drafts_path:
            from . import storage
            try:
                storage.write_json(self.drafts_path, self.drafts)
            except OSError:
                pass

    def _remember_draft(self, agent_id, h, cmd):
        """A text Agent Relay itself left unsent in this agent's box (content-free: loose hash)."""
        self.drafts = [d for d in self.drafts if not (d["agent"] == agent_id and d["hash"] == h)]
        self.drafts.append({"agent": agent_id, "hash": h, "meeting": cmd.get("session_id"), "nonce": cmd["nonce"],
                            "t": time.time()})
        self.drafts = self.drafts[-50:]
        self._save_drafts()

    def _forget_draft(self, agent_id, h):
        n = len(self.drafts)
        self.drafts = [d for d in self.drafts if not (d["agent"] == agent_id and d["hash"] == h)]
        if len(self.drafts) != n:
            self._save_drafts()

    def composer_snapshot(self, agent_id, read_text=False):
        return self.script(agent_id, P.composer_snapshot, {"read_text": read_text})[1]

    def composer_clear(self, agent_id, h, attachments=False):
        st = self.script(agent_id, P.composer_clear, {"hash": h, "attachments": attachments})[1]
        if st.get("ok") and h:
            self._forget_draft(agent_id, h)
        return st

    def inspect(self, agent_id):
        """Read-only diagnostics of the agent's bound chat page over the EXISTING connection:
        binding (page id, URL match, duplicate tabs) and the page structure (P.inspect)."""
        a, cfg = self._agent(agent_id)
        pages = dict(self.pages())
        pin = self.pins.get(agent_id)
        out = {"agent": agent_id, "bound_page": pin, "pinned_url_matches": pin is not None and pages.get(pin) == a["url"],
               "tabs_with_bound_url": sum(1 for u in pages.values() if u == a["url"]),
               "bound_path": (P.split_url(a["url"])[1] or "")[:80]}
        try:
            pid = self.page_id(agent_id)
        except Refused as error:
            out["error"] = str(error)
            return out
        out["page"] = pid
        out["structure"] = _json_of(self._call("evaluate_script", {"pageId": pid, "function": P.inspect(cfg)}, agent_id))
        return out

    def _click_send(self, agent_id, cmd, text, pid, before):
        """Wait (bounded) for the send button to render and become usable after the fill, then
        click it from page JavaScript. The click script re-checks the reply state and that the box
        still holds this transaction's text; script() re-checks the bound tab. Returns None when
        clicked, else the not-sent result. Enter is used instead ONLY if the platform explicitly
        allows it (submit_fallback: "enter"); that is recorded as enter_fallback."""
        _, cfg = self._agent(agent_id)
        start, sub, polls = time.monotonic(), {}, 0
        while True:
            polls += 1
            self._stage[cmd["nonce"]] = "submit_attempt"    # a click may happen inside this call
            try:
                _, sub = self.script(agent_id, P.submit, {"text": text, "nonce": cmd["nonce"]})
            except Refused as error:
                sub = {"clicked": False, "reason": "tab:" + str(error)[:60]}
                break
            if sub.get("clicked") or sub.get("reason") not in ("button_missing", "button_hidden", "button_disabled"):
                break
            if time.monotonic() - start >= self.submit_wait_s:
                break
            time.sleep(0.4)
        waited = int((time.monotonic() - start) * 1000)
        info = {"nonce": cmd["nonce"], "page": pid, "t": time.time(), "before": before, "wait_ms": waited,
                "polls": polls, "selector": sub.get("selector"), "candidates": sub.get("candidates"),
                "reason": None if sub.get("clicked") else sub.get("reason")}
        if sub.get("clicked"):
            self._stage[cmd["nonce"]] = "submitted"
            self.last_submit[agent_id] = dict(info, method="click", pre=sub.get("pre"), events=sub.get("events"))
            self._delivery(agent_id, cmd["nonce"], "submit:click", dict({k: info[k] for k in ("selector", "wait_ms", "polls")},
                                                                       events=sub.get("events")))
            return None
        reason = sub.get("reason") or "unknown"
        if not str(reason).startswith("tab:"):
            self._stage[cmd["nonce"]] = "before_submit"     # the page said it did not click
        if cfg.get("submit_fallback") == "enter" and reason.startswith("button_"):
            self.last_submit[agent_id] = dict(info, method="enter_fallback")
            self._delivery(agent_id, cmd["nonce"], "submit:enter_fallback", reason)
            try:
                self._call("press_key", {"pageId": pid, "key": "Enter"}, agent_id)
            except Refused:
                return {"ok": True, "delivery": "uncertain", "error": "submit_unconfirmed"}
            return None
        # nothing was clicked or pressed: definitely not sent. Our text stays in the box and is
        # remembered as our own, so the next try reuses (or replaces) it instead of typing twice.
        self.last_submit[agent_id] = dict(info, method="not_submitted")
        self.last_fill.setdefault(agent_id, {}).update(nonce=cmd["nonce"], ok=False, error="send_" + reason)
        if reason.startswith("button_") or reason == "composer_changed":
            self._remember_draft(agent_id, P_loose_hash(text), cmd)
        self._delivery(agent_id, cmd["nonce"], "not_sent:submit:" + reason,
                       {k: info[k] for k in ("wait_ms", "polls", "candidates")})
        if reason == "composer_changed":   # not the box we filled: never click into another one
            return {"ok": False, "delivery": "not_sent", "detail": reason, "error": "composer_input_not_accepted"}
        if reason == "content_changed":
            return {"ok": False, "delivery": "not_sent", "detail": reason, "error": "composer_has_other_text"}
        if reason == "composer_empty":     # something emptied the box although we did not submit
            return {"ok": True, "delivery": "uncertain", "error": "submit_unconfirmed"}
        if reason == "reply_in_progress":
            return {"ok": False, "delivery": "not_sent", "detail": reason, "error": "send_button_disabled_streaming"}
        return {"ok": False, "delivery": "not_sent", "detail": reason, "error": "send_button_missing_after_input"}

    def _completion(self, agent_id, reason, a, b=None):
        """Content-free record of how completion was judged (Settings -> Diagnostics)."""
        rec = {"t": time.time(), "agent": agent_id, "reason": reason,
               "a": (a or {}).get("completion"), "b": (b or {}).get("completion")}
        prev = self.last_completion.get(agent_id)
        self.last_completion[agent_id] = rec
        if not prev or prev["reason"] != reason:
            self.completion_log.append(rec)
            self.completion_log = self.completion_log[-300:]

    @staticmethod
    def _still_generating(a, b):
        """Why the reply is not complete yet, or None. Multi-signal: a visible, enabled stop
        button in the composer's control area (hidden / disabled / unrelated ones never count),
        a busy marker on the reply, text that changed between the two samples, or a composer
        that is not usable again. Text stability alone is never enough; the tab being in the
        background or minimised is not a signal either way."""
        ca, cb = a.get("completion") or {}, b.get("completion") or {}
        if "stop_active" in ca or "stop_active" in cb:
            if ca.get("stop_active") or cb.get("stop_active"):
                return "stop_active"
            if ca.get("busy") or cb.get("busy"):
                return "busy_marker"
        elif a.get("streaming") or b.get("streaming"):          # older page script without signals
            return "streaming"
        if a.get("reply") != b.get("reply"):
            return "text_changing"
        # the message box being unusable is NOT a reason to hold back a finished reply (field
        # evidence: stop_active 0, busy false, same text and hash, composer_ready false). It is
        # checked again before the next send (insert -> composer_not_ready). Without that
        # signal the reply must stay unchanged for longer: see _read_latest.
        return None

    def _read_latest(self, cmd):
        agent_id = cmd["site"]
        last = self._last_sent(agent_id, cmd.get("session_id"))
        expect = last and last.get("content")
        _, a = self.script(agent_id, P.state, expect=expect)
        pos = last and last.get("page_turns")
        ours = bool(last) and bool(is_ours(a.get("last_user"), expect, a.get("user_turns"), pos))
        if a.get("choice_required") and ours:
            self._completion(agent_id, "choice_required", a)
            return {"ok": False, "found": False, "error": "answer_choice_required"}
        if a.get("unavailable") and not a.get("streaming") and (not a.get("reply") or not ours):
            # quota used up / error banner and no reply to our message: report, do not keep guessing
            self._completion(agent_id, "unavailable", a)
            return {"ok": False, "found": False, "error": "agent_unavailable:" + a["unavailable"]}
        if not a.get("reply"):
            self._completion(agent_id, "no_reply_yet" if ours else "last_user_not_ours", a)
            return {"found": False}
        time.sleep(self.stable_s)
        _, b = self.script(agent_id, P.state, expect=expect)
        if b.get("choice_required"):
            self._completion(agent_id, "choice_required", a, b)
            return {"ok": False, "found": False, "error": "answer_choice_required"}
        if not b.get("reply"):
            self._completion(agent_id, "reply_vanished", a, b)
            return {"found": False}
        # bound to our send only if the page's last user turn is exactly the text we sent
        reply_to = None
        if last and is_ours(b["last_user"], expect, b.get("user_turns"), pos):
            reply_to = last.get("send_nonce")
        why = self._still_generating(a, b)
        cb = b.get("completion") or {}
        if why is None and cb and not cb.get("composer_ready", True):
            # one completion signal is missing: require the same text (hash and length) in an
            # EARLIER read of this agent at least extra_stable_s ago as well, so a reply that only
            # paused is not cut off
            prev = self._stable.get(agent_id)
            key = (cb.get("reply_hash"), cb.get("reply_len"), reply_to)
            if not prev or prev[0] != key:
                self._stable[agent_id] = (key, time.time())
                why = "stable_wait"
            elif time.time() - prev[1] < self.extra_stable_s:
                why = "stable_wait"
        if why is None:
            self._stable.pop(agent_id, None)
        self._completion(agent_id, why or ("complete" if reply_to else "complete_unlinked"), a, b)
        return {"found": True, "content": b["reply"], "streaming": why is not None, "reply_to_nonce": reply_to,
                "strategy": "mcp_evaluate_script"}

    # -- delivery verification (no activation, no input; page reads only) --------------
    def _delivery(self, agent_id, nonce, phase, evidence):
        self.delivery_log.append({"t": time.time(), "agent": agent_id, "nonce": nonce, "phase": phase,
                                  "evidence": evidence})
        self.delivery_log = self.delivery_log[-300:]

    def _why_unconfirmed(self, agent_id, text, before):
        try:
            _, st = self.script(agent_id, P.state, expect=text)
        except Refused as error:
            return str(error)[:60]
        if st.get("user_turns", 0) <= before:
            return "composer_holds_text" if st.get("composer_hash") == fnv(norm2(text)) else "no_new_user_turn"
        return "new_turn_text_differs"

    def verify_delivery(self, agent_id, text, before=None):
        """Background check of an unconfirmed send. ("sent", evidence) when the chat's newest user
        message is our text (after the turn count we saw before submitting, when known);
        ("not_sent", evidence) when no new user message appeared and the message box still holds
        exactly our text; (None, reason) otherwise. An emptied message box alone is never proof."""
        try:
            _, st = self.script(agent_id, P.state, expect=text)
        except Refused as error:
            return None, str(error)[:60]
        turns = st.get("user_turns", 0)
        sub = self.last_submit.get(agent_id) or {}
        how = self._new_ours(agent_id, st, text, before, sub.get("nonce")) if before is not None else \
            is_ours(st.get("last_user"), text, turns, None)
        if how:
            if sub:
                sub["attach_seen"] = st.get("last_user_attachments")
            return "sent", {"match": how, "turns": turns, "before": before,
                            "reply_after": bool(st.get("reply"))}
        holds = st.get("composer_hash") == fnv(norm2(text))
        comp = st.get("completion") or {}
        idle = not comp.get("stop_active") and comp.get("composer_ready", False)
        if holds and before is not None and turns == before and idle and not matches(st.get("last_user"), text):
            # only a CANDIDATE: the caller decides "not sent" after it has held for a while
            return "not_sent_candidate", {"composer_holds_text": True, "turns": turns, "before": before,
                                          "page_idle": True}
        if before is not None and turns <= before:
            idle = not comp.get("stop_active") and not comp.get("busy")
            return None, "no_new_user_turn" + ("" if not st.get("composer_empty") else "_composer_empty") + \
                ("_idle" if idle and st.get("composer_empty") else "")
        return None, "newest_user_message_differs"

    def clear_composer(self, agent_id, text):
        """Empty the message box ONLY if it holds exactly our unsent text (proven not sent)."""
        _, st = self.script(agent_id, P.clear_if, fnv(norm2(text)))
        return bool(st.get("cleared"))

    def identify(self, agent_id, pid, first, last, n=None):
        """Is tab `pid` this meeting's chat for this agent? Same platform and site, a usable
        chat page, and its FIRST user message is the first text Agent Relay sent there (it
        carries the meeting's intro: goal, participants, numbers) and its LAST user message is
        the last text Agent Relay sent. Returns (ok, reason). Page text is compared, not kept."""
        a, cfg = self._agent(agent_id)
        url = dict(self.pages()).get(pid)
        if not url:
            return False, "tab_closed"
        if P.platform_for_url(self.platforms, url) != a["platform"] or P.split_url(url)[0] != P.split_url(a["url"])[0]:
            return False, "other_site"
        if P.classify(cfg, url) is None:
            return False, "not_a_chat"
        st = _json_of(self._call("evaluate_script", {"pageId": pid, "function": P.state(cfg)}, agent_id))
        if not st.get("user_turns"):
            return False, "empty_chat"
        turns = st.get("user_turns")
        if not is_ours(st.get("first_user"), first, turns, n):
            return False, "first_message_differs"
        if not is_ours(st.get("last_user"), last, turns, n):
            return False, "last_message_differs"
        return True, "verified"

    def candidates(self, agent_id, first, last, n=None):
        """Open tabs of the agent's platform that pass identify(), plus the ones that do not
        (with the reason, path only). Tabs pinned to another agent are skipped."""
        a, cfg = self._agent(agent_id)
        out = []
        others = {pid for aid, pid in self.pins.items() if aid != agent_id}
        for pid, url in self.pages():
            if pid in others or P.platform_for_url(self.platforms, url) != a["platform"]:
                continue
            try:
                ok, why = self.identify(agent_id, pid, first, last, n)
            except Refused as error:
                ok, why = False, str(error)[:60]
            out.append({"page": pid, "path": (P.split_url(url)[1] or "")[:80], "url": url, "ok": ok, "reason": why})
        return out

    def bind_verified(self, agent_id, pid, first, last, n=None):
        ok, why = self.identify(agent_id, pid, first, last, n)
        if not ok:
            raise Refused("session_not_verified:" + why)
        for other, p in list(self.pins.items()):
            if p == pid and other != agent_id:
                raise Refused("tab_bound_to_another_agent")
        self.first_transitions.pop(agent_id, None)
        self.pins[agent_id] = pid
        return dict(self.pages())[pid]
