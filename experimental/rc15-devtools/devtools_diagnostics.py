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
import time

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


_HELPERS = (" const n = (l) => l.reduce((a, s) => { try { return a + document.querySelectorAll(s).length; }"
            " catch (e) { return a; } }, 0);"
            " const f = (l) => { for (const s of l) { try { const e = document.querySelector(s); if (e) return e; }"
            " catch (e) {} } return null; };"
            " const prim = (l) => { try { return l.length > 0 && document.querySelectorAll(l[0]).length > 0; }"
            " catch (e) { return false; } };")


def _dom_script(sel):
    return ("() => { const S = " + json.dumps(sel) + ";" + _HELPERS +
            " const send = f(S.send); const comp = f(S.composer);"
            " return { composer_count: n(S.composer), send_present: !!send,"
            " send_disabled: !!(send && send.disabled), stop_present: !!f(S.stop),"
            " assistant_nodes: n(S.assistant), user_nodes: n(S.user),"
            " composer_primary: prim(S.composer), send_primary: prim(S.send),"
            " assistant_primary: prim(S.assistant),"
            " composer_rich: !!(comp && comp.isContentEditable && comp.tagName !== 'TEXTAREA'),"
            " page_hidden: document.visibilityState === 'hidden',"
            " page_focused: document.hasFocus() }; }")


def _reply_script(sel):
    """Counts, a length and a transient 32-bit FNV hash of the last assistant
    reply. The hash is only compared between samples and is never stored."""
    return ("() => { const S = " + json.dumps(sel) + ";" + _HELPERS +
            " let nodes = []; for (const s of S.assistant) { try { nodes = nodes.concat("
            "Array.from(document.querySelectorAll(s))); } catch (e) {} }"
            " const last = nodes.length ? nodes[nodes.length - 1] : null;"
            " const t = last ? (last.innerText || last.textContent || '') : '';"
            " let h = 2166136261; for (let i = 0; i < t.length; i++) { h ^= t.charCodeAt(i);"
            " h = Math.imul(h, 16777619) >>> 0; }"
            " return { assistant_nodes: nodes.length, last_len: Math.min(t.length, 10000000),"
            " last_hash: h >>> 0, stop_present: !!f(S.stop) }; }")


SW_SCRIPT = ("() => ({ runtime_id_present: typeof chrome !== 'undefined' && !!chrome.runtime && !!chrome.runtime.id,"
             " native_api: typeof chrome !== 'undefined' && !!chrome.runtime && typeof chrome.runtime.connectNative === 'function' })")

# Only these constants can ever be sent to evaluate_script.
FIXED_SCRIPTS = {
    "dom_state_chatgpt": _dom_script(CHATGPT),
    "dom_state_muse": _dom_script(MUSE),
    "reply_state_chatgpt": _reply_script(CHATGPT),
    "reply_state_muse": _reply_script(MUSE),
    "sw_runtime_state": SW_SCRIPT,
    "sw_link_state": None,  # set below
}

DOM_KEYS = {"composer_count": int, "send_present": bool, "send_disabled": bool,
            "stop_present": bool, "assistant_nodes": int, "user_nodes": int,
            "composer_primary": bool, "send_primary": bool, "assistant_primary": bool,
            "composer_rich": bool, "page_hidden": bool, "page_focused": bool}
REPLY_KEYS = {"assistant_nodes": int, "last_len": int, "last_hash": int, "stop_present": bool}
INT_LIMITS = {"last_len": 10000000, "last_hash": 2 ** 32 - 1}
SW_KEYS = {"runtime_id_present": bool, "native_api": bool}

# Candidate 2 (P0-A): the extension's persisted reconnect breaker. Counters only;
# never the host name, messages or anything else from storage.
LINK_SCRIPT = ("async () => { const k = 'agentRelayHostLink';"
               " const area = (typeof chrome !== 'undefined' && chrome.storage) ? chrome.storage.session : null;"
               " const x = area ? ((await area.get(k)) || {})[k] || null : null;"
               " return { storage_available: !!area, link_recorded: !!x,"
               " circuit_open: !!(x && x.open === true),"
               " reconnects: (x && Number.isInteger(x.reconnects) && x.reconnects >= 0) ? Math.min(x.reconnects, 99) : 0,"
               " confirmed_drops: (x && Array.isArray(x.drops)) ? Math.min(x.drops.length, 99) : 0 }; }")
FIXED_SCRIPTS["sw_link_state"] = LINK_SCRIPT
LINK_KEYS = {"storage_available": bool, "link_recorded": bool, "circuit_open": bool,
             "reconnects": int, "confirmed_drops": int}

# --- parsers (measured upstream layout) -----------------------------------
# Upstream 1.15.0 McpResponse.formatPage: "<id>: <url>" for untitled pages,
# "<id>: <title> (<url>)" for titled ones, then optional " [selected]",
# " isolatedContext=<name>" and " webauthn=<label>". The title is page
# content: it is parsed past and never returned.
PAGE_LINE_RE = re.compile(r"^(\d+): (.+?)\s*$")
PAGE_LABELS_RE = re.compile(r"(?: \[selected\]| isolatedContext=\S+| webauthn=\S+)+$")
URL_TOKEN_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:\S*$")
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


def _page_line(line):
    """-> (id, url). Titles are skipped; anything that is not one of the
    measured layouts is rejected, never guessed."""
    m = PAGE_LINE_RE.match(line)
    if not m:
        raise ValueError("unparseable")
    rest = PAGE_LABELS_RE.sub("", m.group(2))
    if rest.endswith(")") and " (" in rest:
        url = rest[rest.rfind(" (") + 2:-1]  # URLs never contain spaces
    else:
        url = rest
    if not URL_TOKEN_RE.match(url):
        raise ValueError("unparseable")
    return int(m.group(1)), url


def parse_pages(text):
    """-> (pages [(id:int, url)], service_workers [(sw_id, url)]).
    Extension pages (upstream "## Extension Pages") are included in pages;
    origin_class() tells them apart from web and browser-internal pages."""
    sections = _section_lines(text)
    pages, workers = [], []
    for line in sections.get("Pages", []) + sections.get("Extension Pages", []):
        pages.append(_page_line(line))
    for line in sections.get("Extension Service Workers", []):
        m = SW_RE.match(line)
        if not m:
            raise ValueError("unparseable")
        workers.append((m.group(1), m.group(2)))
    if "Pages" not in sections and "Extension Pages" not in sections:
        raise ValueError("unparseable")
    return pages, workers


# Kind of each listed target, so evidence never mixes them up.
PAGE_KIND = {"browser_internal": "browser_internal", "extension_own": "extension_page",
             "extension_other": "extension_page"}


def page_kind(origin):
    return PAGE_KIND.get(origin, "web_page")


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
                            or not 0 <= value <= INT_LIMITS.get(key, 100000)):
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
# list_pages is the call that makes upstream launch Chrome, so its tool
# errors are launch failures. Only a fixed reason leaves this module; the
# upstream text (it contains the profile path) is never copied.
LAUNCH_ERRORS = (("already running", "profile_in_use"),
                 ("target closed", "browser_launch_failed"),
                 ("failed to launch", "browser_launch_failed"),
                 ("could not find", "browser_not_found"))


def classify_tool_error(text):
    low = (text or "").lower()
    for needle, reason in LAUNCH_ERRORS:
        if needle in low:
            return reason
    return "browser_tool_error"


def _snapshot(session):
    """One list_pages call parsed to (pages, workers). Raises like a check:
    a tool error is DevToolsUnavailable(<fixed reason>), not 'unparseable'."""
    result = session.call("list_pages")
    if result["is_error"]:
        raise DevToolsUnavailable(classify_tool_error(result["text"]))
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
    kinds = {"browser_internal": 0, "web_page": 0, "extension_page": 0}
    for cls, n in counts.items():
        kinds[page_kind(cls)] += n
    return {"status": "pass", "page_count": len(pages), "origin_classes": counts,
            "page_kinds": kinds,
            "service_workers": {"own": len(own_workers), "other": len(workers) - len(own_workers)},
            # Only browser-internal pages (e.g. the about:blank upstream opens
            # at launch) means no test site tab is open in this browser.
            "only_internal_pages": kinds["web_page"] == 0 and kinds["extension_page"] == 0,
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
        # One sample cannot tell "not started" from "asleep" or "failed".
        return {"status": "not_listed", "worker_state": "not_observed"}
    page_id = pages[0][0] if pages else None
    out = {"status": "pass", "worker_listed": True, "worker_state": "listed_unresponsive",
           # upstream id of THIS worker target (sw-N); a restarted worker gets a new one
           "worker_id": own[0]}
    # Upstream only accepts sw-N ids it has just listed (measured).
    if page_id is not None:
        script = session.call_fixed_script(FIXED_SCRIPTS["sw_runtime_state"],
                                           service_worker_id=own[0])
        if script["is_error"]:
            out["runtime_state"] = "unreadable"
        else:
            out["runtime_state"] = parse_script_result(script["text"], SW_KEYS)
            if out["runtime_state"]["runtime_id_present"]:
                out["worker_state"] = "active"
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
            out["port_open_lines"] = sum("port opened" in t for t in lines)
            out["circuit_open_lines"] = sum("circuit open" in t for t in lines)
            out["circuit_reset_lines"] = sum("circuit reset" in t for t in lines)
        link = session.call_fixed_script(FIXED_SCRIPTS["sw_link_state"], service_worker_id=own[0])
        if link["is_error"]:
            out["link_state"] = "unreadable"
        else:
            try:  # a bad answer here must not hide the rest of the worker check
                out["link_state"] = parse_script_result(link["text"], LINK_KEYS)
            except ValueError:
                out["link_state"] = "unparseable"
    return out


def _host_signal(lines):
    """The CURRENT link state: the latest connect/disconnect after the last circuit reset.

    In connect mode the relay browser (and its worker console) outlives MCP sessions, so an old
    "host not found" from before the Native Host was installed must not outvote a later connect."""
    resets = [i for i, t in enumerate(lines) if "circuit reset" in t]
    recent = lines[resets[-1] + 1:] if resets else lines
    events = [t for t in recent if "native host disconnected" in t or "native host connected" in t]
    if not events:
        return "no_signal"
    last = events[-1]
    if "native host connected" in last:
        return "native_host_connected"
    if HOST_NOT_FOUND in last:
        return "native_host_not_registered"
    return "native_host_disconnected"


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
    # A group that matches only through a fallback selector is early warning
    # that the page changed; the relay itself is not touched by this finding.
    drift = []
    if state["composer_count"] > 0 and not state["composer_primary"]:
        drift.append("composer")
    if state["send_present"] and not state["send_primary"]:
        drift.append("send_button")
    if state["assistant_nodes"] > 0 and not state["assistant_primary"]:
        drift.append("assistant_reply")
    # Observation only. The relay decides completion from native receipts.
    return {"status": "pass", "dom": state, "reply_state": reply,
            "selector_fallback_groups": drift,
            "composer_kind": ("rich_contenteditable" if state["composer_rich"] else
                              "textarea_or_other" if state["composer_count"] else "none"),
            "ambiguous_composer": state["composer_count"] > 1,
            "page_hidden": state["page_hidden"], "page_focused": state["page_focused"],
            "observation_only": True}


@_guard
def observe_reply_stability(session, page_id, site, samples=3, interval=2.0, sleep=time.sleep):
    """Sample the last assistant reply several times. "stable" means the
    reply count, length and content fingerprint did not move and no stop
    button was present; it is a hint about the page, never a completion
    verdict (completion is decided from Native Host receipts only)."""
    key = {"chatgpt": "reply_state_chatgpt", "muse": "reply_state_muse"}.get(site)
    if key is None or not 2 <= samples <= 10:
        return {"status": "unsupported_request"}
    seen = []
    for index in range(samples):
        if index:
            sleep(interval)
        result = session.call_fixed_script(FIXED_SCRIPTS[key], page_id=page_id)
        if result["is_error"]:
            return {"status": "tool_error", "samples": len(seen)}
        seen.append(parse_script_result(result["text"], REPLY_KEYS))
    streaming = any(s["stop_present"] for s in seen)
    distinct = {(s["assistant_nodes"], s["last_len"], s["last_hash"]) for s in seen}
    state = "streaming" if streaming else "stable" if len(distinct) == 1 else "changing"
    return {"status": "pass", "stability": state, "samples": len(seen),
            "distinct_fingerprints": len(distinct), "completion_signal": "observation_only"}


@_guard
def watch_service_worker(session, own_extension_id, samples=5, interval=1.0, sleep=time.sleep):
    """Sample the extension worker over time: listed or not, native-host
    signal, flapping, and reconnect storms. A worker that is sometimes
    unlisted is normal MV3 behaviour; flapping only means 'look closer'."""
    if not 2 <= samples <= 50:
        return {"status": "unsupported_request"}
    trace, signals, attempts = [], [], 0
    for index in range(samples):
        if index:
            sleep(interval)
        snapshot = _snapshot(session)
        listed = any(origin_class(url, own_extension_id) == "extension_own"
                     for _, url in snapshot[1])
        trace.append(listed)
        if listed:
            check = check_service_worker(session, own_extension_id, snapshot)
            signals.append(check.get("host_signal", "no_signal"))
            attempts = max(attempts, check.get("reconnect_attempts", 0))
    flips = sum(1 for a, b in zip(trace, trace[1:]) if a != b)
    return {"status": "pass", "samples": samples, "listed_samples": sum(trace),
            "listed_flips": flips, "flapping": flips >= 3,
            "reconnect_storm": attempts >= 5,
            "last_host_signal": signals[-1] if signals else "worker_never_listed"}


MAX_SETTLE_SECONDS = 120
WORKER_STATES = ("active", "listed_unresponsive", "suspended", "not_observed", "unavailable")


def observe_service_worker(session, own_extension_id, window_seconds, interval=1.0,
                           sleep=time.sleep, clock=time.monotonic):
    """Bounded readiness wait plus worker-state observation in ONE session.

    The first list_pages of a session is the call that launches Chrome, so a
    single sample taken then races the extension start (measured: cloud
    Chrome 151 missed the worker on the first call of a fresh profile). This
    polls until the own worker is listed or ``window_seconds`` (capped) ran
    out, then reports exactly one state:

      active              listed and the fixed runtime script answered
      listed_unresponsive listed, but the runtime script could not run
      suspended           listed earlier by THIS browser session, not listed now (MV3 sleep)
      not_observed        never listed in the window (not started, asleep or failed:
                          this layer cannot tell which, so it does not guess)
      unavailable         the MCP server / browser could not be queried

    Returns (summary, last_snapshot_or_None). Never raises."""
    window = max(0.0, min(float(window_seconds), MAX_SETTLE_SECONDS))
    interval = max(0.25, float(interval))
    start = clock()
    polls, first_seen, snapshot, listed = 0, None, None, False
    ever_listed = bool(getattr(session, "worker_seen", False))
    reason = None
    while True:
        polls += 1
        try:
            snapshot = _snapshot(session)
            reason = None
        except DevToolsUnavailable as error:
            snapshot, reason = None, error.reason
        except ValueError:
            snapshot, reason = None, "unparseable"
        if snapshot is not None:
            listed = any(origin_class(url, own_extension_id) == "extension_own"
                         for _, url in snapshot[1])
            if listed and first_seen is None:
                first_seen = round(clock() - start, 1)
                ever_listed = True
                try:
                    session.worker_seen = True  # reset by the session when it spawns a new browser
                except AttributeError:
                    pass
        if (listed and snapshot is not None) or clock() - start + interval > window \
                or reason in ("profile_in_use", "circuit_open"):
            break
        sleep(interval)
    summary = {"status": "pass", "window_seconds": window, "polls": polls,
               "waited_seconds": round(clock() - start, 1),
               "first_listed_after_seconds": first_seen}
    if snapshot is None:
        summary.update(status="unavailable", worker_state="unavailable",
                       reason=reason or "no_snapshot")
        return summary, None
    if listed:
        state = check_service_worker(session, own_extension_id, snapshot)
        summary["worker_state"] = state.get("worker_state", "listed_unresponsive")
    else:
        summary["worker_state"] = "suspended" if ever_listed else "not_observed"
    return summary, snapshot


def soak(session, own_extension_id, samples, interval, sleep=time.sleep, max_consecutive_failures=3):
    """Long unattended observation with safe degradation. Each round calls
    only read-only checks. After ``max_consecutive_failures`` rounds in which
    the MCP server was unavailable it STOPS observing and says so: it never
    retries forever and never touches the relay."""
    rounds, failures, worst = [], 0, 0
    for index in range(samples):
        if index:
            sleep(interval)
        pages = check_pages(session, own_extension_id)
        if pages.get("status") == "unavailable":
            failures += 1
            worst = max(worst, failures)
            rounds.append("mcp_unavailable")
            if failures >= max_consecutive_failures:
                return {"status": "degraded_stop", "rounds": len(rounds),
                        "reason": "mcp_unavailable", "relay_affected": False,
                        "authority": "none"}
            continue
        failures = 0
        rounds.append("ok" if pages.get("status") == "pass" else pages.get("status", "unknown"))
    return {"status": "completed", "rounds": len(rounds),
            "ok_rounds": rounds.count("ok"), "mcp_unavailable_rounds": rounds.count("mcp_unavailable"),
            "worst_consecutive_failures": worst, "relay_affected": False, "authority": "none"}


def collect(session, own_extension_id, environment, sites=("chatgpt", "muse"),
            settle_seconds=0, sleep=time.sleep, clock=time.monotonic):
    """Run all read-only checks. Never raises DevToolsUnavailable.

    ``settle_seconds`` > 0 first runs the bounded worker observation
    (observe_service_worker) and uses its last snapshot, so a browser that
    the first call just launched is not judged before it finished starting."""
    if environment not in ENVIRONMENTS:
        raise ValueError("environment must be one of " + ", ".join(sorted(ENVIRONMENTS)))
    report = {"schema": SCHEMA, "scope": "observe_only", "authority": "none",
              "environment": environment, "checks": {}}
    # One page snapshot feeds every check so they cannot disagree about
    # whether the service worker was listed (it can appear late).
    snapshot = None
    if settle_seconds:
        readiness, snapshot = observe_service_worker(
            session, own_extension_id, settle_seconds, sleep=sleep, clock=clock)
        report["checks"]["readiness"] = readiness
    else:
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
    readiness = report["checks"].get("readiness")
    if readiness and report["checks"]["service_worker"].get("status") == "not_listed":
        # The window saw more than this one sample did (e.g. listed then asleep).
        report["checks"]["service_worker"]["worker_state"] = readiness["worker_state"]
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
