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
                "composer": ["#prompt-textarea", "form textarea", "[contenteditable='true']"],
                "stop": ["button[data-testid='stop-button']", "button[aria-label='Stop']",
                         "button[aria-label='Stop generating']", "button[aria-label='停止']",
                         "button[aria-label='停止生成']"],
                # The current ChatGPT page also exposes hidden role headings.
                # Prefer the visible message bodies verified on the live page.
                "user": ["div[data-user-message-bubble='true'] [data-search-result-target]"],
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
  const composer = () => {
    if (!STRICT) return q(COMPOSER);
    const visible = turns(COMPOSER).filter(e => e.getClientRects().length && !e.disabled &&
      e.getAttribute('aria-disabled') !== 'true' && !e.readOnly && getComputedStyle(e).visibility === 'visible');
    return visible.length === 1 ? visible[0] : null;
  };
  const recognizable = () => !REQUIRE_TURNS || turns(USER).some(e => text(e)) && turns(ASSISTANT).some(e => text(e));
  const unavailable = () => {      // banner text outside the message turns, nav and sidebars; key only
    const ts = turns(USER).concat(turns(ASSISTANT)), w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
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


def _fn(cfg, body, arg=None):
    """The relay's own text is embedded as a JSON string literal (evaluate_script's args are
    element uids, not values)."""
    return ("() => {\n  const arg = %s, COMPOSER = %s, STOP = %s, USER = %s, ASSISTANT = %s, MODEL = %s, UNAV = %s, STRIP_USER_LABEL = %s, STRICT = %s, REQUIRE_TURNS = %s, MULTIPLE_ANSWERS = %s, FILE_INPUT = %s, UPLOAD_BUSY = %s, UPLOAD_ERROR = %s, LOGIN = %s, SEND = %s, MODEL_HINT = %s;%s%s\n}"
            % (json.dumps(arg), json.dumps(cfg["composer"]), json.dumps(cfg["stop"]), json.dumps(cfg["user"]),
               json.dumps(cfg["assistant"]), json.dumps(cfg.get("model", [])),
               json.dumps(cfg.get("unavailable", UNAVAILABLE)), json.dumps(cfg.get("strip_user_label", False)),
               json.dumps(cfg.get("strict_composer", False)), json.dumps(cfg.get("require_turns", False)), json.dumps(cfg.get("multiple_answers", False)),
               json.dumps(cfg.get("file_input", ["input[type='file']"])),
               json.dumps(cfg.get("upload_busy", ["[role='progressbar']", "[aria-busy='true']", "[data-testid*='upload'][data-state='loading']"])),
               json.dumps(cfg.get("upload_error", ["[data-testid*='upload-error']"])),
               json.dumps(cfg.get("login", [])),
               json.dumps(cfg.get("send", ["button[data-testid='send-button']", "#composer-submit-button",
                                           "button[aria-label='Send message']", "button[aria-label='发送消息']",
                                           "button[aria-label='发送']"])),
               json.dumps(cfg.get("model_hint", "")), _COMMON, body))


def probe(cfg, arg=None):
    return _fn(cfg, """
  if (arg && location.href !== arg) return {ok: false};
  const c = composer();
  return {ok: !!c && recognizable(), composer_found: !!c, document_readiness_verified: document.readyState === 'complete',
          streaming: !!q(STOP), model: model(), unavailable: unavailable(), origin: location.origin,
          login: LOGIN.length > 0 && !!q(LOGIN)};""")


def insert(cfg, arg):
    """Put the relay's text into an EMPTY composer (refuse while a reply streams). Uses the
    browser's own editing command, so multi-line text is not submitted early."""
    return _fn(cfg, """
  const c = composer();
  if (!c || !recognizable()) return {ok: false, error: 'unsupported_chat_page'};
  if (q(STOP)) return {ok: false, error: 'reply_in_progress'};
  const un = unavailable();
  if (un) return {ok: false, error: 'agent_unavailable:' + un};
  const val = () => (c.value !== undefined ? c.value : text(c)) || '';
  if (val().trim()) return {ok: false, error: 'composer_not_empty'};
  c.focus();
  let inserted = false;
  try { inserted = document.execCommand('insertText', false, arg); } catch (e) { inserted = false; }
  if (!inserted || !val().trim()) {
    if (c.value !== undefined) {
      const set = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(c), 'value').set;
      set.call(c, arg); c.dispatchEvent(new Event('input', {bubbles: true}));
    }
  }
  const normalize = s => s.replace(/\\s+/g, ' ').trim();
  return {ok: normalize(val()) === normalize(arg), user_turns: turns(USER).length, origin: location.origin};""", arg)


FILE_TYPES = {   # what each site's own uploader accepts (best known; unverified sites use "default")
    "default": [".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf", ".docx", ".doc", ".txt", ".md", ".py", ".js", ".ts",
                ".java", ".c", ".cpp", ".cs", ".go", ".rs", ".json", ".yaml", ".yml", ".html", ".css", ".sql", ".sh"],
    "chatgpt": ["+", ".xlsx", ".xls", ".csv", ".pptx", ".zip"],
    "gemini": ["+", ".xlsx", ".csv"],
    "claude": ["+", ".csv", ".xlsx"],
}


def accepts(platform_key, cfg, filename):
    ext = os.path.splitext(filename.lower())[1]
    own = cfg.get("file_types") or FILE_TYPES.get(platform_key)
    allowed = (FILE_TYPES["default"] + own[1:]) if own and own[:1] == ["+"] else (own or FILE_TYPES["default"])
    return ext in allowed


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


def submit(cfg, arg=None):
    """Click the site's own send button from page JavaScript (submit_mode "click"). Returns
    clicked: false when no enabled button is found (the caller then uses Enter)."""
    return _fn(cfg, """
  const b = SEND.map((s) => document.querySelector(s)).find((e) => e && !e.disabled && e.getAttribute('aria-disabled') !== 'true');
  if (!b) return {clicked: false};
  b.click();
  return {clicked: true};""")


def upload_state(cfg, arg=None):
    return _fn(cfg, """
  const busy = UPLOAD_BUSY.some((s) => document.querySelector(s));
  const err = UPLOAD_ERROR.some((s) => document.querySelector(s));
  return {busy, error: err};""")


def state(cfg, arg=None):
    """The last user turn and the assistant turn after it (if any)."""
    return _fn(cfg, """
  const us = turns(USER), as = turns(ASSISTANT);
  const lastUser = us.length ? us[us.length - 1] : null;
  const replies = lastUser ? as.filter(a => (lastUser.compareDocumentPosition(a) & Node.DOCUMENT_POSITION_FOLLOWING)
      && (!MULTIPLE_ANSWERS || a.getClientRects().length && text(a))) : [];
  const choiceRequired = MULTIPLE_ANSWERS && replies.length > 1;
  const reply = choiceRequired ? null : replies.at(-1);
  const c = q(COMPOSER);
  const rawUser = lastUser ? text(lastUser) : null;
  // Muse includes the speaker label in its visible bubble.
  const userText = rawUser && STRIP_USER_LABEL ? rawUser.replace(/^(?:You|你)\\s*[:：]\\s*/i, '') : rawUser;
  return {user_turns: us.length, last_user: userText,
          reply: reply ? text(reply) : null, choice_required: choiceRequired, streaming: !!q(STOP), unavailable: unavailable(),
          composer_empty: !c || !((c.value !== undefined ? c.value : text(c)) || '').trim(), origin: location.origin};""")
