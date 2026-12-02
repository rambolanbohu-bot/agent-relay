"""RC15 read-only browser diagnostics built on devtools_session.

Every check returns fixed identifiers, booleans and counts. No URL, title,
message text, header or cookie is ever copied into evidence (see
devtools_redact). Evidence is observation only: ``authority`` is always
"none" and nothing here may be used to resend, complete or approve.

Parsers match the text layout measured from chrome-devtools-mcp 1.15.0
(cloud Linux headless Chrome 151). Upstream may change that layout; an
unparseable response yields status "unparseable", never a guess.
"""
import json
import re

from devtools_redact import fingerprint, find_leaks, origin_class
from devtools_session import DevToolsUnavailable

SCHEMA = "rc15-devtools-evidence-v1"
# Strict separation of evidence kinds: a report must say where it came from.
ENVIRONMENTS = frozenset(("simulated", "cloud_linux_headless",
                          "windows_real_chrome"))

# Selectors mirror transport/extension/content.js (a test fails on drift).
CHATGPT = {
    "composer": ["#prompt-textarea", "form textarea", "[contenteditable='true']"],
    "send": ["button[data-testid='send-button']",
             "button[data-testid='composer-send-button']",
             "button[aria-label='Send message']", "button[aria-label='Send prompt']",
             "button[aria-label='Send']", "form button[type='submit']"],
    "stop": ["button[data-testid='stop-button']", "button[aria-label='Stop']",
             "button[aria-label='Stop generating']"],
    "assistant": ["[data-message-author-role='assistant']"],
    "user": ["[data-message-author-role='user']"],
}
MUSE = {
    "composer": ["textarea", "[contenteditable='true']"],
    "send": ["button[aria-label='Send']", "button[type='submit']", "form button"],
    "stop": [],
    "assistant": ["[data-message-author-role='assistant']"],
    "user": ["[data-message-author-role='user']"],
}


def _dom_script(sel):
    return ("() => { const S = " + json.dumps(sel) + ";"
            " const n = (l) => l.reduce((a, s) => { try { return a + document.querySelectorAll(s).length; }"
            " catch (e) { return a; } }, 0);"
            " const f = (l) => { for (const s of l) { try { const e = document.querySelector(s); if (e) return e; }"
            " catch (e) {} } return null; };"
            " const send = f(S.send);"
            " return { composer_count: n(S.composer), send_present: !!send,"
            " send_disabled: !!(send && send.disabled), stop_present: !!f(S.stop),"
            " assistant_nodes: n(S.assistant), user_nodes: n(S.user) }; }")


SW_SCRIPT = ("() => ({ runtime_id_present: typeof chrome !== 'undefined' && !!chrome.runtime && !!chrome.runtime.id,"
             " native_api: typeof chrome !== 'undefined' && !!chrome.runtime && typeof chrome.runtime.connectNative === 'function' })")

# Only these constants can ever be sent to evaluate_script.
FIXED_SCRIPTS = {
    "dom_state_chatgpt": _dom_script(CHATGPT),
    "dom_state_muse": _dom_script(MUSE),
    "sw_runtime_state": SW_SCRIPT,
}

DOM_KEYS = {"composer_count": int, "send_present": bool, "send_disabled": bool,
            "stop_present": bool, "assistant_nodes": int, "user_nodes": int}
SW_KEYS = {"runtime_id_present": bool, "native_api": bool}

# --- parsers (measured upstream layout) -----------------------------------
PAGE_RE = re.compile(r"^(\d+): (\S+)(?: \[selected\])?\s*$")
SW_RE = re.compile(r"^(sw-\d+): (\S+)\s*$")
EXT_RE = re.compile(r'^id=(\S+) "(.*)" v(\S+) (Enabled|Disabled)\s*$')
CONSOLE_RE = re.compile(r"^msgid=(\d+) \[([A-Za-z]+)\] (.*)$")
NET_RE = re.compile(r"^reqid=(\d+) (\S+) (\S+) \[(\S+)\]\s*$")
JSON_BLOCK_RE = re.compile(r"```json\s*(.*?)\s*```", re.S)


def _section_lines(text):
    section, rows = None, {}
    for line in text.splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
            rows.setdefault(section, [])
        elif section is not None and line.strip():
            rows[section].append(line)
    return rows


def parse_pages(text):
    """-> (pages [(id:int, url)], service_workers [(sw_id, url)])"""
    sections = _section_lines(text)
    pages, workers = [], []
    for line in sections.get("Pages", []):
        m = PAGE_RE.match(line)
        if not m:
            raise ValueError("unparseable")
        pages.append((int(m.group(1)), m.group(2)))
    for line in sections.get("Extension Service Workers", []):
        m = SW_RE.match(line)
        if not m:
            raise ValueError("unparseable")
        workers.append((m.group(1), m.group(2)))
    if "Pages" not in sections:
        raise ValueError("unparseable")
    return pages, workers


def parse_extensions(text):
    if "No unpacked extensions found" in text:
        return []
    out = []
    for line in _section_lines(text).get("Extensions", []):
        m = EXT_RE.match(line)
        if not m:
            raise ValueError("unparseable")
        out.append({"id": m.group(1), "version": m.group(3)[:20],
                    "enabled": m.group(4) == "Enabled"})
    return out


def parse_console(text):
    if "no console messages found" in text:
        return []
    out = []
    for line in _section_lines(text).get("Console messages", []):
        if line.startswith("Showing "):
            continue
        m = CONSOLE_RE.match(line)
        if not m:
            raise ValueError("unparseable")
        out.append((m.group(2).lower(), m.group(3)))
    return out


def parse_network(text):
    if "No requests found" in text:
        return []
    out = []
    for line in _section_lines(text).get("Network requests", []):
        if line.startswith("Showing "):
            continue
        m = NET_RE.match(line)
        if not m:
            raise ValueError("unparseable")
        out.append((m.group(2), m.group(3), m.group(4)))
    return out


def parse_script_result(text, schema):
    m = JSON_BLOCK_RE.search(text)
    if not m:
        raise ValueError("unparseable")
    data = json.loads(m.group(1))
    if not isinstance(data, dict) or set(data) != set(schema):
        raise ValueError("unparseable")
    clean = {}
    for key, kind in schema.items():
        value = data[key]
        if kind is int and (isinstance(value, bool) or not isinstance(value, int)
                            or not 0 <= value <= 100000):
            raise ValueError("unparseable")
        if kind is bool and not isinstance(value, bool):
            raise ValueError("unparseable")
        clean[key] = value
    return clean


def _status_class(code):
    if code.isdigit() and len(code) == 3:
        return code[0] + "xx"
    return "failed_or_other"


def _guard(fn):
    """Turn every failure into a fixed status so one broken check cannot
    stop the others or raise into the caller."""
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except DevToolsUnavailable as error:
            return {"status": "unavailable", "reason": error.reason}
        except ValueError:
            return {"status": "unparseable"}
        except Exception:
            return {"status": "internal_error"}
    wrapper.__name__ = fn.__name__
    return wrapper


# --- checks ----------------------------------------------------------------
def _snapshot(session):
    """One list_pages call parsed to (pages, workers). Raises like a check."""
    result = session.call("list_pages")
    if result["is_error"]:
        raise ValueError("tool_error")
    return parse_pages(result["text"])


@_guard
def check_pages(session, own_extension_id, snapshot=None):
    pages, workers = snapshot or _snapshot(session)
    counts = {}
    for _, url in pages:
        cls = origin_class(url, own_extension_id)
        counts[cls] = counts.get(cls, 0) + 1
    own_workers = [w for w, url in workers
                   if origin_class(url, own_extension_id) == "extension_own"]
    return {"status": "pass", "page_count": len(pages), "origin_classes": counts,
            # Mirrors the adapter's ambiguous_site_tabs rule: more than one
            # tab per site means the relay needs an explicit binding.
            "ambiguous_chatgpt_tabs": counts.get("chatgpt", 0) > 1,
            "ambiguous_muse_tabs": counts.get("muse", 0) > 1,
            "own_service_worker_listed": bool(own_workers)}


@_guard
def check_extension(session, own_extension_id):
    if "list_extensions" not in session.tools:
        return {"status": "capability_missing", "needs": "categoryExtensions"}
    result = session.call("list_extensions")
    if result["is_error"]:
        return {"status": "tool_error"}
    found = [e for e in parse_extensions(result["text"])
             if e["id"].lower() == own_extension_id.lower()]
    if not found:
        return {"status": "extension_missing"}
    if not found[0]["enabled"]:
        return {"status": "extension_disabled"}
    return {"status": "pass", "version": found[0]["version"]}


# Console lines written by transport/extension/background.js log().
HOST_NOT_FOUND = "native messaging host not found"


@_guard
def check_service_worker(session, own_extension_id, snapshot=None):
    """Observe the extension service worker. A worker that is not listed may
    simply be suspended (MV3), so that is reported as not_listed, not failed."""
    pages, workers = snapshot or _snapshot(session)
    own = [w for w, url in workers
           if origin_class(url, own_extension_id) == "extension_own"]
    if not own:
        return {"status": "not_listed"}
    page_id = pages[0][0] if pages else None
    out = {"status": "pass", "worker_listed": True}
    # Upstream only accepts sw-N ids it has just listed (measured).
    if page_id is not None:
        script = session.call_fixed_script(FIXED_SCRIPTS["sw_runtime_state"],
                                           service_worker_id=own[0])
        if script["is_error"]:
            out["runtime_state"] = "unreadable"
        else:
            out["runtime_state"] = parse_script_result(script["text"], SW_KEYS)
        console = session.call("list_console_messages",
                               {"pageId": page_id, "serviceWorkerId": own[0]})
        if console["is_error"]:
            out["console"] = "unreadable"
        else:
            lines = [t for _, t in parse_console(console["text"])
                     if "[agent-relay-adapter]" in t]
            out["host_signal"] = _host_signal(lines)
            out["adapter_log_lines"] = len(lines)
            out["reconnect_attempts"] = sum("reconnect attempt" in t for t in lines)
    return out


def _host_signal(lines):
    disconnected = [t for t in lines if "native host disconnected" in t]
    if any(HOST_NOT_FOUND in t for t in disconnected):
        return "native_host_not_registered"
    if disconnected:
        return "native_host_disconnected"
    if any("native host connected" in t for t in lines):
        return "native_host_connected"
    return "no_signal"


@_guard
def check_console(session, page_id):
    result = session.call("list_console_messages", {"pageId": page_id})
    if result["is_error"]:
        return {"status": "tool_error"}
    rows = parse_console(result["text"])
    by_type, errors = {}, {}
    for kind, text in rows:
        by_type[kind] = by_type.get(kind, 0) + 1
        if kind == "error":
            fp = fingerprint(text)
            errors[fp] = errors.get(fp, 0) + 1
    top = sorted(errors.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    return {"status": "pass", "by_type": by_type,
            "error_fingerprints": [{"fp": k, "count": v} for k, v in top]}


@_guard
def check_network(session, page_id, own_extension_id=None):
    result = session.call("list_network_requests", {"pageId": page_id})
    if result["is_error"]:
        return {"status": "tool_error"}
    by_origin, by_status = {}, {}
    for _, url, code in parse_network(result["text"]):
        o = origin_class(url, own_extension_id)
        by_origin[o] = by_origin.get(o, 0) + 1
        s = _status_class(code)
        by_status[s] = by_status.get(s, 0) + 1
    return {"status": "pass", "by_origin": by_origin, "by_status": by_status}


@_guard
def check_dom(session, page_id, site):
    key = {"chatgpt": "dom_state_chatgpt", "muse": "dom_state_muse"}.get(site)
    if key is None:
        return {"status": "unsupported_site"}
    result = session.call_fixed_script(FIXED_SCRIPTS[key], page_id=page_id)
    if result["is_error"]:
        return {"status": "tool_error"}
    state = parse_script_result(result["text"], DOM_KEYS)
    if state["composer_count"] == 0:
        reply = "composer_missing"
    elif state["stop_present"]:
        reply = "streaming"
    else:
        reply = "idle"
    # Observation only. The relay decides completion from native receipts.
    return {"status": "pass", "dom": state, "reply_state": reply,
            "observation_only": True}


def collect(session, own_extension_id, environment, sites=("chatgpt", "muse")):
    """Run all read-only checks. Never raises DevToolsUnavailable."""
    if environment not in ENVIRONMENTS:
        raise ValueError("environment must be one of " + ", ".join(sorted(ENVIRONMENTS)))
    report = {"schema": SCHEMA, "scope": "observe_only", "authority": "none",
              "environment": environment, "checks": {}}
    # One page snapshot feeds every check so they cannot disagree about
    # whether the service worker was listed (it can appear late).
    try:
        snapshot = _snapshot(session)
    except (DevToolsUnavailable, ValueError):
        snapshot = None
    pages = check_pages(session, own_extension_id, snapshot) if snapshot else \
        check_pages(session, own_extension_id)
    report["checks"]["pages"] = pages
    report["checks"]["extension"] = check_extension(session, own_extension_id)
    report["checks"]["service_worker"] = check_service_worker(
        session, own_extension_id, snapshot) if snapshot else \
        check_service_worker(session, own_extension_id)
    if snapshot:
        for page_id, url in snapshot[0]:
            site = origin_class(url, own_extension_id)
            if site in sites:
                report["checks"].setdefault(site, []).append({
                    "console": check_console(session, page_id),
                    "network": check_network(session, page_id, own_extension_id),
                    "dom": check_dom(session, page_id, site)})
    leaks = find_leaks(report)
    if leaks:
        raise EvidenceLeak([(p, k) for p, k in leaks])
    return report


class EvidenceLeak(Exception):
    """Evidence tripped the leak scanner and must not be stored."""

    def __init__(self, leaks):
        super().__init__("evidence_leak")
        self.leaks = leaks
