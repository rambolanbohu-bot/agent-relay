"""Platform adapters: configuration only (selectors + allowed hosts), plus the fixed page
scripts that use them. Adding a platform = adding an entry here (or in
relay_data/platforms.json); no engine or transport code changes.

ChatGPT and Muse selectors are taken from the Candidate 8 extension (content.js).
"verified": False means the selectors have not been checked on today's real site.
Scripts read only the bound chat's message turns and composer, never the sidebar,
other tabs, cookies, storage or credentials.
"""
import json
import os
import re
from urllib.parse import urlsplit

_ROLE = lambda r: ["[data-message-author-role='%s']" % r, "[data-author-role='%s']" % r,  # noqa: E731
                   "[data-role='%s']" % r, "[data-sender='%s']" % r,
                   "[data-conversation-role='%s']" % r, "[data-message-role='%s']" % r]

# Text outside the chat's message turns that means the agent cannot continue (quota used up,
# error banner, frozen conversation). Only the matching key is returned, never page text.
UNAVAILABLE = [
    ["quota", r"(you'?ve|you have) (reached|hit) (your|the) .{0,60}limit|usage (cap|limit)|limit (resets|will reset)"
              r"|out of (messages|credits)|已达到.{0,20}(上限|限额|限制)|额度.{0,6}(用完|用尽|耗尽|不足)|次数.{0,6}(用完|上限)"],
    ["error", r"something went wrong|an error occurred|conversation (is )?too long|网络错误|出错了|发生错误"],
]

BUILTIN = {
    "chatgpt": {"name": "ChatGPT", "hosts": ["chatgpt.com"], "verified": False,
                "new_chat": [r"^/(\?.*)?$", r"^/g/[^/]+/?(\?.*)?$"], "chat": [r"^/c/[\w-]+", r"^/g/[^/]+/c/[\w-]+"],
                "composer": ["#prompt-textarea", "form textarea", "[contenteditable='true']"], "strict_composer": True,
                "stop": ["button[data-testid='stop-button']", "button[aria-label='Stop']",
                         "button[aria-label='Stop generating']", "button[aria-label='停止']",
                         "button[aria-label='停止生成']"],
                # The current ChatGPT page also exposes hidden role headings.
                # Prefer the visible message bodies verified on the live page.
                "user": ["div[data-user-message-bubble='true'] [data-search-result-target]",
                         "div[data-user-message-bubble='true']", "div[data-message-author-role='user']"],
                "user_dedupe": True,       # one node per message: the innermost visible match
                "assistant": ["div[data-response-body]"],
                "multiple_answers": True,
                # the model of the bound chat is only READ (never changed); Instant is expected
                "model": ["button[data-testid='model-switcher-dropdown-button']", "[data-testid='model-switcher']",
                          "[data-testid*='model-switcher']", "button[aria-label*='model' i]", "button[aria-label*='模型']"],
                # read-only fallback: a visible button labelled with a model name (zh "即时" included)
                "model_hint": r"\b(instant|thinking|auto|pro|gpt[- ]?[\d.o]+\w*)\b|即时|思考|自动|专业",
                "preferred_model": r"instant|即时", "preferred_model_label": "Instant", "new_chat_path": "/",
                "login": ["button[data-testid='login-button']", "a[data-testid='login-button']"]},
    "muse": {"name": "Muse", "hosts": ["muse.ai"], "verified": False, "strip_user_label": True,
             "new_chat": [r"^/(new|chat)?/?(\?.*)?$"], "chat": [r"^/(chat|c)/[\w-]+"],
             "composer": ["textarea", "[contenteditable='true']"], "new_chat_path": "/",
             "stop": ["button[aria-label='Stop']", "button[aria-label='停止']"],
             "user": _ROLE("user"), "assistant": _ROLE("assistant")},
    "claude": {"name": "Claude", "hosts": ["claude.ai"], "verified": False,
               "new_chat": [r"^/new/?(\?.*)?$", r"^/(\?.*)?$"], "chat": [r"^/chat/[\w-]+"], "new_chat_path": "/new",
               "composer": ["div[contenteditable='true'].ProseMirror", "[contenteditable='true']"],
               "stop": ["button[aria-label='Stop response']", "[data-is-streaming='true']"],
               "user": ["[data-testid='user-message']"], "assistant": [".font-claude-response"]},
    "gemini": {"name": "Gemini", "hosts": ["gemini.google.com"], "verified": False,
               "new_chat": [r"^/app/?(\?.*)?$", r"^/(\?.*)?$"], "chat": [r"^/app/[0-9a-f]{8,}"], "new_chat_path": "/app",
               "composer": ["rich-textarea [role='textbox'][contenteditable='true']"],
               "strict_composer": True, "preferred_model": r"fast|快速", "preferred_model_label": "Fast",
               "stop": ["button[aria-label='Stop response']", "button[aria-label='停止回复']",
                        "button[aria-label='停止回答']"],
               "user": ["user-query"], "assistant": ["model-response"]},
    # reserved: page structure not verified yet (generic role selectors)
    "grok": {"name": "Grok", "hosts": ["grok.com"], "verified": False, "new_chat_path": "/",
             "new_chat": [r"^/(\?.*)?$"], "chat": [r"^/(c|chat)/[\w-]+"],
             "composer": ["textarea", "[contenteditable='true']"], "strict_composer": True,
             "stop": ["button[aria-label='Stop']", "button[aria-label='停止']"],
             "user": _ROLE("user"), "assistant": _ROLE("assistant")},
}


def load(data_dir=None):
    """Built-in platforms plus relay_data/platforms.json (same keys; overrides/additions)."""
    out = {k: dict(v) for k, v in BUILTIN.items()}
    path = os.path.join(data_dir, "platforms.json") if data_dir else None
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            for key, cfg in json.load(f).items():
                out[key] = dict(out.get(key, {}), **cfg)
    return out


def compatible_chat(platforms, url, template, name):
    """An explicitly chosen template for one already-open HTTPS conversation."""
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        raise ValueError("unsupported_chat_page") from None
    if (template not in BUILTIN or parsed.scheme != "https" or not parsed.hostname
            or parsed.username or parsed.password or port not in (None, 443)
            or not parsed.path.strip("/") or parsed.query or parsed.fragment
            or platform_for_url(BUILTIN, url) or platform_for_url(platforms, url)):
        raise ValueError("unsupported_chat_page")
    _, path = split_url(url)
    source = BUILTIN[template]
    return {
        "name": name or parsed.hostname, "hosts": [parsed.hostname], "verified": False,
        "new_chat": [], "chat": [r"^" + re.escape(path) + r"$"],
        "composer": source["composer"], "stop": source["stop"],
        "user": source["user"], "assistant": source["assistant"],
        "strip_user_label": source.get("strip_user_label", False),
        "strict_composer": True, "require_turns": True,
    }


def platform_for_url(platforms, url):
    host = (url.split("/")[2] if url.count("/") >= 2 else "").split(":")[0]
    for key, cfg in platforms.items():
        if any(host == h or host.endswith("." + h) for h in cfg.get("hosts", [])) and (not cfg.get("require_turns") or classify(cfg, url)):
            return key
    return None


def split_url(url):
    m = re.match(r"^(https?)://([^/?#]+)(.*)$", url or "")
    if not m:
        return None, None
    return m.group(1) + "://" + m.group(2), (m.group(3) or "/")


def new_chat_url(cfg, url):
    """The new-chat page on the same site as an agent's saved URL (V2: every new meeting
    starts a fresh chat there)."""
    origin, _ = split_url(url)
    if origin is None:
        return None
    return url if classify(cfg, url) == "new" else origin + cfg.get("new_chat_path", "/")


def classify(cfg, url):
    """'new' (a new-chat landing page whose URL changes on the first message), 'chat' (one
    conversation) or None."""
    _, path = split_url(url)
    if path is None:
        return None
    if any(re.match(p, path) for p in cfg.get("new_chat", [])):
        return "new"
    if any(re.match(p, path) for p in cfg.get("chat", [])):
        return "chat"
    return None


_COMMON = r"""
  const q = (sels) => { for (const s of sels) { const e = document.querySelector(s); if (e) return e; } return null; };
  const turns = (sels) => { const seen = new Set(); const out = [];
    for (const s of sels) for (const e of document.querySelectorAll(s)) if (!seen.has(e)) { seen.add(e); out.push(e); }
    return out.sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) ? -1 : 1); };
  const text = (e) => (e.innerText || e.textContent || '').trim();
  // user messages: with USER_DEDUPE several selectors may match the same message at different
  // depths; keep one node per message (the innermost visible match with text)
  const userTurns = () => {
    const all = turns(USER);
    if (!USER_DEDUPE) return all;
    const vis = all.filter((e) => e.getClientRects().length && text(e));
    return vis.filter((e) => !vis.some((o) => o !== e && e.contains(o)));
  };
  // a stable id of the message a node belongs to (no content)
  const msgId = (e) => { const m = e && e.closest('[data-message-id]'); return m ? m.getAttribute('data-message-id') : null; };
  // strict platforms: every selector match is a CANDIDATE; only a visible, sized, editable box
  // outside sidebars and message turns counts, the innermost of nested editors; exactly one must
  // remain (none or several: no box, nothing is typed)
  const editable = (e) => (e.tagName === 'TEXTAREA' || e.tagName === 'INPUT') ? !e.disabled && !e.readOnly : e.isContentEditable;
  const pickComposer = () => {
    const all = turns(COMPOSER), msgs = userTurns().concat(turns(ASSISTANT));
    const info = all.map((e) => { const r = e.getBoundingClientRect();
      const why = !shown(e) ? 'hidden' : (r.width < 20 || r.height < 10) ? 'too_small'
        : (e.disabled || e.getAttribute('aria-disabled') === 'true') ? 'disabled' : !editable(e) ? 'not_editable'
        : e.closest('nav, aside') ? 'in_sidebar' : msgs.some((t) => t.contains(e)) ? 'in_message' : null;
      return {e, why, sel: COMPOSER.findIndex((s) => e.matches(s))}; });
    let ok = info.filter((x) => !x.why);
    ok = ok.filter((x) => !ok.some((y) => y !== x && x.e.contains(y.e)));
    return {el: ok.length === 1 ? ok[0].e : null, reason: ok.length === 1 ? 'unique_valid' : ok.length ? 'ambiguous' : 'no_valid',
            info, valid: ok.length};
  };
  const composer = () => STRICT ? pickComposer().el : q(COMPOSER);
  // the box filled in this transaction (kept in the page's JS memory, not in the DOM)
  const RELAY = Symbol.for('agentRelay.composer');
  // an element the user could actually see (not display:none / hidden / aria-hidden / inert /
  // zero-size / opacity 0). Layout is computed for background and minimised tabs too, so this
  // does not depend on the tab being in front.
  const shown = (e) => {
    if (!e || !e.isConnected || !e.getClientRects().length) return false;
    for (let n = e; n && n.nodeType === 1; n = n.parentElement) {
      const cs = getComputedStyle(n);
      if (cs.display === 'none' || cs.visibility === 'hidden' || cs.visibility === 'collapse' || +cs.opacity === 0) return false;
      if (n.hidden || n.getAttribute('aria-hidden') === 'true' || n.inert) return false;
    }
    return true;
  };
  const usable = (e) => !e.disabled && e.getAttribute('aria-disabled') !== 'true';
  // a stop button counts only if it is visible, enabled and in the composer's control area
  // (or, on a site without a composer form, outside nav / sidebars / message turns)
  const stopInfo = () => {
    const c = composer();
    const area = c && (c.closest('form') || c.closest('[class*="composer" i]'));
    const all = turns(STOP);
    let visible = 0, enabled = 0, active = 0, selector = null;
    for (const e of all) {
      const v = shown(e), u = usable(e);
      const inArea = area ? area.contains(e) : !e.closest('nav, aside') && !userTurns().concat(turns(ASSISTANT)).some((t) => t.contains(e));
      if (v) visible++;
      if (v && u) enabled++;
      if (v && u && inArea) { active++; if (selector === null) selector = STOP.findIndex((x) => e.matches(x)); }
    }
    return {stop_found: all.length, stop_visible: visible, stop_enabled: enabled, stop_active: active, stop_selector: selector};
  };
  // ONE comparison rule (mirrored in browser.py: norm2 / loose / matches): Unicode NFC, invisible
  // characters removed, non-breaking spaces as spaces, whitespace collapsed
  const nrm = (s) => s.normalize('NFC').replace(/[\u200b-\u200d\u2060\ufeff]/g, '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  // "loose": what a rich-text editor keeps of Markdown typed into it (list markers, quote and
  // heading marks, emphasis and code marks become formatting) - all other characters must match
  const loose = (s) => s.normalize('NFC').replace(/[\u200b-\u200d\u2060\ufeff]/g, '').replace(/\u00a0/g, ' ')
    .split(/\r?\n/).map((l) => l.replace(/^\s*(?:[-*+\u2022]\s+|\d+[.)]\s+|>\s?|#{1,6}\s+)/, '')).join('\n')
    .replace(/[`*_~]/g, '').replace(/\s+/g, '');
  const cmp = (a, b) => { const x = nrm(a), y = nrm(b); if (!x || !y) return null; if (x === y) return 'exact';
    if (x.replace(/\s+/g, '') === y.replace(/\s+/g, '')) return 'compact'; return loose(a) === loose(b) ? 'loose' : null; };
  // send-button candidates: every element matching a configured selector, plus buttons inside the
  // message box's form whose own label / test id / id names sending (voice, attach, stop, model
  // and similar controls excluded). Only UI attributes are reported, never page text.
  const SEND_RE = /send|发送|submit|提交/i;
  const NOT_SEND_RE = /voice|语音|dictat|听写|speech|attach|附件|upload|上传|stop|停止|添加|plus|search|搜索|model|模型|tool|工具/i;
  const sendCandidates = () => {
    const c = composer(), area = c && (c.closest('form') || c.closest('[class*="composer" i]'));
    const seen = new Set(), list = [];
    SEND.forEach((s, i) => { for (const e of document.querySelectorAll(s)) if (!seen.has(e)) { seen.add(e); list.push({el: e, sel: 's' + i}); } });
    if (area) for (const e of area.querySelectorAll('button, [role="button"]')) {
      if (seen.has(e)) continue;
      const lab = [e.getAttribute('aria-label'), e.getAttribute('data-testid'), e.id, e.getAttribute('title'),
                   e.getAttribute('type') === 'submit' ? 'submit' : ''].join(' ');
      if (SEND_RE.test(lab) && !NOT_SEND_RE.test(lab)) { seen.add(e); list.push({el: e, sel: 'pattern'}); }
    }
    for (const x of list) { x.visible = shown(x.el); x.enabled = x.visible && usable(x.el); }
    return list;
  };
  const sendSummary = (list) => list.slice(0, 8).map((x) => ({sel: x.sel, visible: x.visible, enabled: x.enabled,
                                                              testid: x.el.getAttribute('data-testid') || null}));
  // a visible alert / toast on the page: only WHICH kind (UNAVAILABLE keys) or "other", never its text
  const alertKey = () => {
    const els = [...document.querySelectorAll('[role="alert"], [role="status"], [data-testid*="toast" i], [class*="toast" i]')]
      .filter((e) => shown(e) && (e.innerText || '').trim());
    if (!els.length) return null;
    const s = els.map((e) => e.innerText).join(' ').slice(0, 4000);
    for (const [k, re] of UNAV) if (new RegExp(re, 'i').test(s)) return k;
    return 'other';
  };
  const voiceState = () => { const c = composer(), area = c && (c.closest('form') || c.closest('[class*="composer" i]'));
    const v = area && [...area.querySelectorAll('button, [role="button"]')].find((e) =>
      /voice|语音|speech|dictat|听写/i.test([e.getAttribute('aria-label'), e.getAttribute('data-testid')].join(' ')));
    return !v ? 'missing' : !shown(v) ? 'hidden' : usable(v) ? 'enabled' : 'disabled'; };
  // attachment-like nodes (no content is read): images / canvases / background images of a real
  // size, file / attachment / preview / thumbnail test ids, download links; the outermost of nested
  const ATTACH_SEL = 'img, canvas, [data-testid*="file" i], [data-testid*="attachment" i], [data-testid*="preview" i], ' +
                     '[data-testid*="thumbnail" i], a[download], [style*="background-image"]';
  const attachNodes = (root) => {
    const all = [...root.querySelectorAll(ATTACH_SEL)].filter((e) => {
      if (!shown(e) || e.closest('nav, aside')) return false;
      const media = e.tagName === 'IMG' || e.tagName === 'CANVAS' || (e.getAttribute('style') || '').includes('background-image');
      if (!media) return true;
      const r = e.getBoundingClientRect();
      return r.width >= 24 && r.height >= 24;
    });
    return all.filter((e) => !all.some((o) => o !== e && o.contains(e)));
  };
  const removeButtons = (root) => [...root.querySelectorAll('button, [role="button"]')].filter((e) => shown(e) &&
    /remove|delete|删除|移除|clear|取消/i.test([e.getAttribute('aria-label'), e.getAttribute('title'), e.getAttribute('data-testid')].join(' ')));
  // the message box plus what surrounds it (attachment tray, buttons) up to - not including - the
  // conversation: never a node that contains a message, a sidebar, or most of the window
  const composerRegion = () => {
    const c = composer();
    if (!c) return null;
    const msgs = userTurns().concat(turns(ASSISTANT));
    let r = c;
    for (let i = 0; i < 8 && r.parentElement && r.parentElement !== document.body; i++) {
      const p = r.parentElement;
      if (msgs.some((m) => p.contains(m)) || p.querySelector('nav, aside, [role="navigation"]') ||
          p.getBoundingClientRect().height > window.innerHeight * 0.6) break;
      r = p;
    }
    return r;
  };
  // the whole container of ONE message: the highest ancestor that contains no other message
  const ownContainer = (n) => {
    const others = userTurns().concat(turns(ASSISTANT)).filter((o) => o !== n && !n.contains(o) && !o.contains(n));
    let c = n;
    while (c.parentElement && c.parentElement !== document.body && !others.some((o) => c.parentElement.contains(o)) &&
           !c.parentElement.querySelector('nav, aside, form')) c = c.parentElement;
    return c;
  };
  const editorText = (c) => { try { const d = c.pmViewDesc && c.pmViewDesc.node; return d ? d.textContent : null; }
                              catch (e) { return null; } };
  const sendState = () => { const l = sendCandidates();
    return !l.length ? 'missing' : l.some((x) => x.enabled) ? 'enabled' : l.some((x) => x.visible) ? 'disabled' : 'hidden'; };
  const fnv = (s) => { let h = 0x811c9dc5; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
    return (h >>> 0).toString(16); };
  // why the message box cannot take the next message (diagnostics; null = ready)
  const composerState = () => {
    if (STRICT) { const p = pickComposer(); if (p.el) return usable(p.el) ? null : 'disabled';
                  return p.reason === 'ambiguous' ? 'ambiguous' : p.info.length ? (p.info[0].why || 'unknown') : 'missing'; }
    const all = turns(COMPOSER);
    if (!all.length) return 'missing';
    if (all.some((e) => shown(e) && usable(e) && !e.readOnly && e.getAttribute('contenteditable') !== 'false')) return null;
    const e = all.find((x) => shown(x)) || all[0];
    if (!shown(e)) return 'hidden';
    if (e.disabled) return 'disabled';
    if (e.getAttribute('aria-disabled') === 'true') return 'aria_disabled';
    if (e.readOnly) return 'readonly';
    if (e.getAttribute('contenteditable') === 'false') return 'not_editable';
    return 'unknown';
  };
  const recognizable = () => !REQUIRE_TURNS || userTurns().some(e => text(e)) && turns(ASSISTANT).some(e => text(e));
  const unavailable = () => {      // banner text outside the message turns, nav and sidebars; key only
    const ts = userTurns().concat(turns(ASSISTANT)), w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let s = '', n;
    while ((n = w.nextNode()) && s.length < 20000) {
      const p = n.parentElement;
      if (!p || p.closest('nav, aside, script, style, textarea, [contenteditable="true"]') || ts.some((t) => t.contains(p))) continue;
      s += ' ' + n.nodeValue;
    }
    for (const [k, re] of UNAV) if (new RegExp(re, 'i').test(s)) return k;
    return null;
  };
  const label = (m) => [m.getAttribute('aria-label'), text(m), m.getAttribute('title')].filter(Boolean).join(' ')
    .replace(/\s+/g, ' ').trim().slice(0, 60);
  const model = () => {
    for (const s of MODEL) for (const m of document.querySelectorAll(s)) { const l = label(m); if (l) return l; }
    if (!MODEL_HINT) return null;            // fallback: a visible button whose own label names a model
    const re = new RegExp(MODEL_HINT, 'i');
    for (const m of document.querySelectorAll('button, [role="button"], [role="combobox"]')) {
      if (m.closest('nav, aside, [data-message-author-role], [data-response-body], [data-user-message-bubble]')) continue;
      if (!m.getClientRects().length) continue;
      const l = label(m);
      if (l && l.length <= 40 && re.test(l)) return l;
    }
    return null;
  };
"""


def _fn(cfg, body, arg=None, is_async=False):
    """The relay's own text is embedded as a JSON string literal (evaluate_script's args are
    element uids, not values)."""
    return (("async () => {" if is_async else "() => {") + "\n  const arg = %s, COMPOSER = %s, STOP = %s, USER = %s, ASSISTANT = %s, MODEL = %s, UNAV = %s, STRIP_USER_LABEL = %s, STRICT = %s, REQUIRE_TURNS = %s, MULTIPLE_ANSWERS = %s, FILE_INPUT = %s, UPLOAD_BUSY = %s, UPLOAD_ERROR = %s, LOGIN = %s, SEND = %s, MODEL_HINT = %s, BUSY = %s, USER_DEDUPE = %s;%s%s\n}"
            % (json.dumps(arg), json.dumps(cfg["composer"]), json.dumps(cfg["stop"]), json.dumps(cfg["user"]),
               json.dumps(cfg["assistant"]), json.dumps(cfg.get("model", [])),
               json.dumps(cfg.get("unavailable", UNAVAILABLE)), json.dumps(cfg.get("strip_user_label", False)),
               json.dumps(cfg.get("strict_composer", False)), json.dumps(cfg.get("require_turns", False)), json.dumps(cfg.get("multiple_answers", False)),
               json.dumps(cfg.get("file_input", ["input[type='file']"])),
               json.dumps(cfg.get("upload_busy", ["[role='progressbar']", "[aria-busy='true']", "[data-testid*='upload'][data-state='loading']"])),
               json.dumps(cfg.get("upload_error", ["[data-testid*='upload-error']"])),
               json.dumps(cfg.get("login", [])),
               json.dumps(cfg.get("send", ["button[data-testid='send-button']", "#composer-submit-button",
                                           "button[aria-label='Send prompt']", "button[aria-label='发送提示']",
                                           "button[aria-label='Send message']", "button[aria-label='发送消息']",
                                           "button[aria-label='发送']"])),
               json.dumps(cfg.get("model_hint", "")),
               json.dumps(cfg.get("busy", ["[data-is-streaming='true']", ".result-streaming", "[aria-busy='true']"])),
               json.dumps(cfg.get("user_dedupe", False)),
               _COMMON, body))


def probe(cfg, arg=None):
    return _fn(cfg, """
  if (arg && location.href !== arg) return {ok: false};
  const c = composer();
  return {ok: !!c && recognizable(), composer_found: !!c, document_readiness_verified: document.readyState === 'complete',
          streaming: stopInfo().stop_active > 0, model: model(), unavailable: unavailable(), origin: location.origin,
          login: LOGIN.length > 0 && !!q(LOGIN)};""")


def insert(cfg, arg):
    """Put the relay's text into an EMPTY composer (refuse while a reply streams). Uses the
    browser's own editing command, so multi-line text is not submitted early."""
    return _fn(cfg, """
  const c = composer();
  if (!c && STRICT) {                                       // no uniquely valid box: nothing is typed
    const p = pickComposer(), dis = p.info.filter((x) => x.why === 'disabled');
    if (!p.valid && dis.length === 1) return {ok: false, error: 'composer_not_ready', composer_reason: 'disabled'};
    return {ok: false, error: 'unsupported_chat_page', composer_pick: p.reason, composer_candidates: p.info.length};
  }
  if (!c || !recognizable()) return {ok: false, error: 'unsupported_chat_page'};
  // only clear-cut states of the box we would type into (a box that merely looks hidden to the
  // readiness heuristic is still tried: the typed text is verified below and after submit)
  const cw = c.disabled ? 'disabled' : c.getAttribute('aria-disabled') === 'true' ? 'aria_disabled' :
    c.readOnly ? 'readonly' : c.getAttribute('contenteditable') === 'false' ? 'not_editable' : null;
  if (cw) return {ok: false, error: 'composer_not_ready', composer_reason: cw};
  if (stopInfo().stop_active > 0) return {ok: false, error: 'reply_in_progress'};
  const un = unavailable();
  if (un) return {ok: false, error: 'agent_unavailable:' + un};
  const T = typeof arg === 'string' ? arg : arg.text, OWN = (arg && arg.own) || [];
  const rich = c.value === undefined;
  const val = () => (c.value !== undefined ? c.value : text(c)) || '';
  const pick = STRICT ? pickComposer() : null;
  const diag = (stage, method) => { const ed = rich ? editorText(c) : null;
    return {stage, method, composer_kind: rich ? 'contenteditable' : 'textarea',
      composer_pick: pick ? pick.reason : 'first_match', composer_candidates: pick ? pick.info.length : null,
      composer_tag: c.tagName.toLowerCase(), composer_id: c.id || null, composer_testid: c.getAttribute('data-testid'),
      expected_len: T.length, expected_hash: fnv(nrm(T)), actual_len: val().length, actual_hash: fnv(nrm(val())),
      dom_len: (c.value !== undefined ? c.value : c.textContent || '').length, visible_len: rich ? (c.innerText || '').length : val().length,
      editor_len: ed === null ? null : ed.length, send_button: sendState()}; };
  const ok = (m) => m === 'exact' || m === 'compact' || (m === 'loose' && rich);
  // stage 1: what is already in the box
  let stage = 'fill';
  if (val().trim()) {
    if (ok(cmp(val(), T))) stage = 'reuse';                 // this transaction's full text, not submitted yet
    else if (OWN.includes(fnv(loose(val())))) stage = 'replace_own';   // Relay's own earlier unsent text
    else return Object.assign({ok: false, error: 'composer_has_other_text'}, diag('precheck', null));  // never touched
  }
  if (stage === 'replace_own') {
    c.focus();
    try { document.execCommand('selectAll', false, null); document.execCommand('delete', false, null); } catch (e) {}
    if (val().trim() && c.value !== undefined) {
      const set = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(c), 'value').set;
      set.call(c, ''); c.dispatchEvent(new Event('input', {bubbles: true}));
    }
    if (val().trim()) return Object.assign({ok: false, error: 'composer_has_other_text'}, diag('clear_own', null));
  }
  // stage 2: fill (a rich editor gets a plain-text paste, so Markdown is not turned into lists)
  let method = stage === 'reuse' ? 'reuse' : null;
  if (!method) {
    c.focus();
    if (rich) {
      try { const dt = new DataTransfer(); dt.setData('text/plain', T);
        c.dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true})); } catch (e) {}
      if (val().trim()) method = 'paste';
    }
    if (!method) { try { if (document.execCommand('insertText', false, T) && val().trim()) method = 'insertText'; } catch (e) {} }
    if (!method && c.value !== undefined) {
      const set = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(c), 'value').set;
      set.call(c, T); c.dispatchEvent(new Event('input', {bubbles: true})); method = 'value';
    }
  }
  // stage 3: verify the box holds exactly this text (same rule as everywhere else), and for a rich
  // editor that the text is also visibly rendered and in the editor's own document when readable
  const m = cmp(val(), T);
  if (!ok(m)) return Object.assign({ok: false, error: val().trim() ? 'composer_fill_mismatch' : 'composer_fill_empty',
                                    match: m, own_hash: val().trim() ? fnv(loose(val())) : null}, diag(stage, method));
  if (rich && !(c.innerText || '').trim())
    return Object.assign({ok: false, error: 'composer_fill_not_visible', own_hash: fnv(loose(val()))}, diag(stage, method));
  const ed = rich ? editorText(c) : null;
  if (ed !== null && loose(ed) !== loose(T))
    return Object.assign({ok: false, error: 'editor_state_mismatch', own_hash: fnv(loose(val()))}, diag(stage, method));
  if (arg && arg.nonce) window[RELAY] = {nonce: arg.nonce, ref: new WeakRef(c)};
  const us0 = userTurns(), lu0 = us0.length ? us0[us0.length - 1] : null;
  return Object.assign({ok: true, match: m, user_turns: us0.length, origin: location.origin,
                        last_user_hash: lu0 ? fnv(nrm(text(lu0))) : null, last_user_id: msgId(lu0),
                        user_ids: us0.slice(-8).map(msgId)}, diag(stage, method));""", arg)


FILE_TYPES = {   # what each site's own uploader accepts (best known; unverified sites use "default")
    "default": [".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf", ".docx", ".doc", ".txt", ".md", ".py", ".js", ".ts",
                ".java", ".c", ".cpp", ".cs", ".go", ".rs", ".json", ".yaml", ".yml", ".html", ".css", ".sql", ".sh"],
    "chatgpt": ["+", ".xlsx", ".xls", ".csv", ".pptx", ".zip"],
    "gemini": ["+", ".xlsx", ".csv"],
    "claude": ["+", ".csv", ".xlsx"],
}


# Per-platform attachment capabilities (AR-FIX-003). "verified" = seen working on the real site;
# everything else is the platform's documented / expected behaviour and must be confirmed in the
# Windows acceptance. Images Relay converts are converted for real (decoded + re-encoded), never by
# renaming: AVIF / WebP in the target page with Chrome's own image decoder (canvas -> PNG), HEIC /
# HEIF with Pillow + pillow-heif when installed. The original file is always kept.
APP_MAX_MB = 20
CAPS = {
    "chatgpt": {"max_mb": 20, "max_count": 10,
                "images": {".png": "send", ".jpg": "send", ".jpeg": "send", ".webp": "send", ".gif": "send",
                           ".avif": "convert:image/png", ".heic": "convert:heic", ".heif": "convert:heic"},
                "files": {".pdf": "send", ".docx": "send", ".txt": "send", ".csv": "send", ".xlsx": "send", ".md": "send"},
                "verified": [".png"]},
    "muse": {"max_mb": 20, "max_count": 5,
             "images": {".png": "send", ".jpg": "send", ".jpeg": "send", ".webp": "convert:image/png",
                        ".avif": "convert:image/png", ".heic": "convert:heic", ".heif": "convert:heic"},
             "files": {".pdf": "send", ".txt": "send", ".md": "send"},
             "verified": [".png"]},
}
CAPS_DEFAULT = {"max_mb": 20, "max_count": 5,
                "images": {".png": "send", ".jpg": "send", ".jpeg": "send", ".avif": "convert:image/png"},
                "files": {".pdf": "send", ".txt": "send"}, "verified": []}


def caps(platform_key):
    return CAPS.get(platform_key, CAPS_DEFAULT)


def heic_converter():
    try:
        import pillow_heif  # noqa: F401
        from PIL import Image  # noqa: F401
        return True
    except ImportError:
        return False


def compat(platform_key, filename, size):
    """What happens to this file for this platform: action "send", "convert" (to: a MIME type, or
    "heic") or "reject" (reason: unsupported_type / too_large / heic_converter_missing)."""
    c = caps(platform_key)
    ext = os.path.splitext((filename or "").lower())[1]
    rule = c["images"].get(ext) or c["files"].get(ext)
    limit = min(APP_MAX_MB, c.get("max_mb", APP_MAX_MB))
    out = {"ext": ext, "limit_mb": limit, "verified": ext in c.get("verified", []),
           "kind": "image" if ext in c["images"] else "file"}
    if not rule:
        return dict(out, action="reject", reason="unsupported_type")
    if size > limit * 1024 * 1024:
        return dict(out, action="reject", reason="too_large")
    if rule.startswith("convert:"):
        to = rule.split(":", 1)[1]
        if to == "heic" and not heic_converter():
            return dict(out, action="reject", reason="heic_converter_missing")
        return dict(out, action="convert", to="image/jpeg" if to == "heic" else to)
    return dict(out, action="send")


def caps_summary(platform_key):
    c = caps(platform_key)
    return {"images": sorted(k for k, v in c["images"].items() if v == "send" or v.startswith("convert")),
            "convert": sorted(k for k, v in c["images"].items() if v.startswith("convert")),
            "files": sorted(c["files"]), "max_mb": min(APP_MAX_MB, c.get("max_mb", APP_MAX_MB)),
            "max_count": c.get("max_count"), "verified": c.get("verified", []), "heic": heic_converter()}


def accepts(platform_key, cfg, filename):
    ext = os.path.splitext(filename.lower())[1]
    own = cfg.get("file_types") or FILE_TYPES.get(platform_key)
    allowed = (FILE_TYPES["default"] + own[1:]) if own and own[:1] == ["+"] else (own or FILE_TYPES["default"])
    return ext in allowed


def attach_file(cfg, arg):
    """Give one file to the chat the way a user's drop / file choice does, without any dialog or
    OS input: the file (arg: name, type, base64) is assigned to the chat's own file input through a
    DataTransfer and input/change are dispatched; if the page has no file input, it is dropped onto
    the message box (drop events with the same DataTransfer). Returns the baseline of attachment
    evidence in the message-box area so upload_state can tell whether the page accepted it."""
    return _fn(cfg, """
  const c = composer();
  if (!c) return {ok: false, error: 'composer_not_found'};
  const area = c.closest('form') || c.closest('[class*="composer" i]') || c.parentElement;
  const region = composerRegion() || area;
  const bin = atob(arg.data), bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  let file = new File([bytes], arg.name, {type: arg.type});
  let converted = null;
  if (arg.convert) {        // real conversion: Chrome decodes the image, a canvas re-encodes it (full size)
    try {
      const bmp = await createImageBitmap(file);
      const cv = document.createElement('canvas'); cv.width = bmp.width; cv.height = bmp.height;
      cv.getContext('2d').drawImage(bmp, 0, 0);
      const blob = await new Promise((res) => cv.toBlob(res, arg.convert, 0.95));
      if (!blob) return {ok: false, error: 'convert_failed'};
      const ext = arg.convert === 'image/png' ? '.png' : '.jpg';
      file = new File([blob], arg.name.replace(/\\.[^.]+$/, '') + ext, {type: arg.convert});
      converted = {name: file.name, type: file.type, size: file.size, width: bmp.width, height: bmp.height};
    } catch (e) { return {ok: false, error: 'convert_failed'}; }
  }
  const dt = new DataTransfer(); dt.items.add(file);
  const base = {previews: attachNodes(region).length, removes: removeButtons(region).length};
  let inp = null;
  for (const s of FILE_INPUT) { inp = area.querySelector(s) || document.querySelector(s); if (inp) break; }
  if (inp) {
    try { inp.files = dt.files; } catch (e) { return {ok: false, error: 'file_input_rejected'}; }
    inp.dispatchEvent(new Event('input', {bubbles: true}));
    inp.dispatchEvent(new Event('change', {bubbles: true}));
    return {ok: true, via: 'file_input', base, converted};
  }
  const target = c;
  for (const type of ['dragenter', 'dragover', 'drop'])
    target.dispatchEvent(new DragEvent(type, {dataTransfer: dt, bubbles: true, cancelable: true}));
  return {ok: true, via: 'drop', base, converted};""", arg, is_async=True)


def expose_file_input(cfg, arg):
    """Make the chat's own file input reachable for one MCP upload_file call (label = arg).
    Prefers the input inside the composer's form; reverted by hide_file_input."""
    return _fn(cfg, """
  const c = composer();
  const scope = c && (c.closest('form') || c.closest('[class*="composer"]'));
  const sels = FILE_INPUT;
  let inp = null;
  for (const s of sels) { inp = (scope && scope.querySelector(s)) || document.querySelector(s); if (inp) break; }
  if (!inp) return {ok: false, error: 'file_input_not_found'};
  inp.dataset.relayStyle = inp.getAttribute('style') || '';
  inp.dataset.relayLabel = inp.getAttribute('aria-label') || '';
  inp.setAttribute('aria-label', arg);
  inp.style.cssText += ';display:block!important;visibility:visible!important;position:fixed!important;left:0;top:0;width:2px;height:2px;opacity:0.01!important;';
  return {ok: true};""", arg)


def hide_file_input(cfg, arg):
    return _fn(cfg, """
  const inp = document.querySelector('[aria-label="' + arg + '"]');
  if (inp) { inp.setAttribute('style', inp.dataset.relayStyle || ''); inp.setAttribute('aria-label', inp.dataset.relayLabel || '');
    if (!inp.getAttribute('aria-label')) inp.removeAttribute('aria-label'); delete inp.dataset.relayStyle; delete inp.dataset.relayLabel; }
  return {ok: true};""", arg)


def clear_if(cfg, arg):
    """Empty the message box only if its normalised text hashes to arg (our proven-unsent text)."""
    return _fn(cfg, """
  const c = composer();
  if (!c) return {cleared: false};
  const val = () => (c.value !== undefined ? c.value : text(c)) || '';
  if (fnv(nrm(val())) !== arg) return {cleared: false};
  c.focus();
  let done = false;
  try { document.execCommand('selectAll', false, null); done = document.execCommand('delete', false, null); } catch (e) { done = false; }
  if (!done && c.value !== undefined) {
    const set = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(c), 'value').set;
    set.call(c, ''); c.dispatchEvent(new Event('input', {bubbles: true}));
  }
  return {cleared: !val().trim()};""", arg)


def inspect(cfg, arg=None):
    """READ-ONLY structure of the bound chat page for diagnostics: message-box candidates (tag, id,
    role, test id, contenteditable, visible, size, editable, text length + hash, container), the
    chosen box and why, and send / voice button candidates. No text, no typing, no clicks."""
    return _fn(cfg, """
  const desc = (e) => { const r = e.getBoundingClientRect(), f = e.closest('form');
    return {tag: e.tagName.toLowerCase(), id: e.id || null, role: e.getAttribute('role'), testid: e.getAttribute('data-testid'),
            aria_label: e.getAttribute('aria-label'), contenteditable: e.getAttribute('contenteditable'),
            visible: shown(e), width: Math.round(r.width), height: Math.round(r.height),
            editable: editable(e) && usable(e), text_len: ((e.value !== undefined ? e.value : e.innerText) || '').length,
            text_hash: fnv(nrm((e.value !== undefined ? e.value : e.innerText) || '')),
            editor_len: (() => { const t = editorText(e); return t === null ? null : t.length; })(),
            container: f ? {tag: 'form', id: f.id || null, testid: f.getAttribute('data-testid')} : null}; };
  const p = pickComposer(), chosen = composer();
  const area = chosen && (chosen.closest('form') || chosen.closest('[class*="composer" i]'));
  const buttons = area ? [...area.querySelectorAll('button, [role="button"]')] : [];
  const sends = sendCandidates();
  return {strict: STRICT, composer_candidates: p.info.map((x) => Object.assign(desc(x.e), {selector: x.sel, rejected: x.why})),
          chosen: chosen ? Object.assign(desc(chosen), {reason: STRICT ? p.reason : 'first_match'}) : null,
          chosen_reason: STRICT ? p.reason : (chosen ? 'first_match' : 'missing'),
          send_candidates: sends.map((x) => ({sel: x.sel, tag: x.el.tagName.toLowerCase(), id: x.el.id || null,
                                               testid: x.el.getAttribute('data-testid'), aria_label: x.el.getAttribute('aria-label'),
                                               visible: x.visible, enabled: x.enabled, in_composer_area: !!(area && area.contains(x.el))})),
          area_buttons: buttons.slice(0, 15).map((e) => ({tag: e.tagName.toLowerCase(), id: e.id || null,
                                                         testid: e.getAttribute('data-testid'), aria_label: e.getAttribute('aria-label'),
                                                         type: e.getAttribute('type'), visible: shown(e), enabled: usable(e)})),
          stop: stopInfo(), visibility: document.visibilityState, ready_state: document.readyState};""")


def composer_snapshot(cfg, arg=None):
    """What the message box holds before a meeting uses it: text length + loose hash (the text only
    with arg.read_text, to keep a copy before an approved clean-up), attachments and remove buttons
    in the message-box area. Read only."""
    return _fn(cfg, """
  const c = composer();
  if (!c) return {ok: false, error: 'composer_not_found'};
  const v = (c.value !== undefined ? c.value : text(c)) || '';
  const region = composerRegion() || c;
  return {ok: true, text_len: v.trim().length, loose_hash: v.trim() ? fnv(loose(v)) : null,
          text: arg && arg.read_text ? v : null, attachments: attachNodes(region).length,
          removes: removeButtons(region).length};""", arg)


def composer_clear(cfg, arg):
    """Empty the message box (only if it still holds the text with arg.hash) and, with
    arg.attachments, remove the attachments in the message-box area with the page's own remove
    buttons. Returns what is left. Never touches the conversation or a reply being generated."""
    return _fn(cfg, """
  const c = composer();
  if (!c) return {ok: false, error: 'composer_not_found'};
  const val = () => (c.value !== undefined ? c.value : text(c)) || '';
  if (arg.hash && val().trim() && fnv(loose(val())) !== arg.hash) return {ok: false, error: 'changed'};
  if (val().trim()) {
    c.focus();
    try { document.execCommand('selectAll', false, null); document.execCommand('delete', false, null); } catch (e) {}
    if (val().trim() && c.value !== undefined) {
      const set = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(c), 'value').set;
      set.call(c, ''); c.dispatchEvent(new Event('input', {bubbles: true}));
    }
  }
  const region = composerRegion() || c;
  if (arg.attachments) for (const b of removeButtons(region)) b.click();
  return {ok: true, text_len: val().trim().length, attachments: attachNodes(region).length};""", arg)


def submit(cfg, arg=None):
    """Click the site's own send button from page JavaScript (submit_mode "click"). Right before
    the click it re-checks that no reply is being generated and that the message box still holds
    exactly this transaction's text (arg.text, same comparison rule as the fill). Returns
    clicked: false with a reason (button_missing / button_hidden / button_disabled /
    content_changed / composer_empty / reply_in_progress) and the candidate summary."""
    return _fn(cfg, """
  const T = arg && arg.text;
  const list = sendCandidates(), cands = sendSummary(list);
  if (stopInfo().stop_active > 0) return {clicked: false, reason: 'reply_in_progress', candidates: cands};
  const c = composer();
  if (T != null) {
    if (!c) return {clicked: false, reason: 'composer_missing', candidates: cands};
    const rec = window[RELAY];
    if (STRICT && arg.nonce && !(rec && rec.nonce === arg.nonce && rec.ref.deref() === c))
      return {clicked: false, reason: 'composer_changed', candidates: cands};
    const rich = c.value === undefined, v = (c.value !== undefined ? c.value : text(c)) || '';
    if (!v.trim()) return {clicked: false, reason: 'composer_empty', candidates: cands};
    const m = cmp(v, T);
    if (!(m === 'exact' || m === 'compact' || (m === 'loose' && rich))) return {clicked: false, reason: 'content_changed', candidates: cands};
  }
  const best = list.find((x) => x.enabled);
  if (!best) return {clicked: false, reason: !list.length ? 'button_missing' : list.some((x) => x.visible) ? 'button_disabled' : 'button_hidden',
                     candidates: cands};
  const form = best.el.closest('form'), ev = {};
  const onClick = (e) => { ev.click = {trusted: e.isTrusted, e}; };
  const onSubmit = (e) => { ev.submit = {e}; };
  best.el.addEventListener('click', onClick, true);
  if (form) form.addEventListener('submit', onSubmit, true);
  const pre = {turns: userTurns().length, composer_len: ((c && (c.value !== undefined ? c.value : text(c))) || '').length};
  best.el.click();
  best.el.removeEventListener('click', onClick, true);
  if (form) form.removeEventListener('submit', onSubmit, true);
  const events = {click_fired: !!ev.click, click_trusted: ev.click ? ev.click.trusted : null,
                  click_default_prevented: ev.click ? ev.click.e.defaultPrevented : null,
                  form_submit_fired: !!ev.submit, submit_default_prevented: ev.submit ? ev.submit.e.defaultPrevented : null,
                  composer_len_right_after: ((c && (c.value !== undefined ? c.value : text(c))) || '').length};
  return {clicked: true, selector: best.sel, candidates: cands, pre, events};""", arg)


def upload_state(cfg, arg=None):
    """Upload evidence in the message-box area: the file name shown, or more previews than before
    (arg: name, base), no progress indicator, no upload error; plus whether sending is possible."""
    return _fn(cfg, """
  const busy = UPLOAD_BUSY.some((s) => document.querySelector(s));
  const err = UPLOAD_ERROR.some((s) => document.querySelector(s));
  const area = composerRegion();
  if (!arg || !area) return {busy, error: err};
  const previews = attachNodes(area).length, removes = removeButtons(area).length;
  const b0 = arg.base || {};
  const stem = arg.name.replace(/\\.[^.]+$/, '');
  const named = (area.innerText || '').includes(arg.name) || (stem.length >= 4 && (area.innerText || '').includes(stem)) ||
    [...area.querySelectorAll('[title], [aria-label], img[alt]')].some((e) =>
      [e.getAttribute('title'), e.getAttribute('aria-label'), e.getAttribute('alt')].join(' ').includes(arg.name));
  return {busy, error: err, named, previews, removes, more_previews: previews > (b0.previews || 0),
          more_removes: removes > (b0.removes || 0), region_tag: area.tagName.toLowerCase(), send: sendState()};""", arg)


def state(cfg, arg=None):
    """The last user turn and the assistant turn after it (if any)."""
    return _fn(cfg, """
  const us = userTurns(), as = turns(ASSISTANT);
  const lastUser = us.length ? us[us.length - 1] : null;
  const after = lastUser ? as.filter(a => (lastUser.compareDocumentPosition(a) & Node.DOCUMENT_POSITION_FOLLOWING)
      && (!MULTIPLE_ANSWERS || shown(a) && text(a))) : [];
  // one answer may contain nested answer bodies: only the outermost ones are separate answers
  const replies = after.filter((a) => !after.some((b) => b !== a && b.contains(a)));
  const choiceRequired = MULTIPLE_ANSWERS && replies.length > 1;
  const reply = choiceRequired ? null : replies.at(-1);
  const c = composer();
  const strip = (t) => t && STRIP_USER_LABEL ? t.replace(/^(?:You|你)\\s*[:：]\\s*/i, '') : t;
  const rawUser = lastUser ? text(lastUser) : null;
  const userText = strip(rawUser);     // Muse includes the speaker label in its visible bubble
  const replyText = reply ? text(reply) : null;
  const turn = reply && (reply.closest('article, [data-testid^="conversation-turn"], [data-message-author-role]') || reply);
  const busy = !!turn && BUSY.some((s) => turn.matches(s) || turn.querySelector(s));
  const stop = stopInfo();
  const composerWhy = composerState();
  const composerReady = composerWhy === null;
  const box = lastUser && ownContainer(lastUser);
  const attachCount = box ? attachNodes(box).length : 0;
  return {user_turns: us.length, last_user: userText, first_user: us.length ? strip(text(us[0])) : null,
          last_user_id: msgId(lastUser), last_user_attachments: attachCount,
          reply: replyText, choice_required: choiceRequired, streaming: stop.stop_active > 0 || busy,
          unavailable: unavailable(),
          composer_empty: !c || !((c.value !== undefined ? c.value : text(c)) || '').trim(), origin: location.origin,
          composer_hash: c ? fnv(nrm((c.value !== undefined ? c.value : text(c)) || '')) : null,
          // content-free completion signals (diagnostics): counts, flags, length and a short hash only
          signals: {send: sendState(), voice: voiceState(), alert: alertKey(), path_hash: fnv(location.pathname),
                    composer_len: c ? ((c.value !== undefined ? c.value : text(c)) || '').length : null},
          completion: Object.assign(stop, {busy, composer_ready: composerReady, composer_reason: composerWhy,
                                           replies: replies.length,
                                           reply_len: replyText ? replyText.length : 0,
                                           reply_hash: replyText ? fnv(replyText) : null,
                                           visibility: document.visibilityState})};""")
