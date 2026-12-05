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

_ROLE = lambda r: ["[data-message-author-role='%s']" % r, "[data-author-role='%s']" % r,  # noqa: E731
                   "[data-role='%s']" % r, "[data-sender='%s']" % r,
                   "[data-conversation-role='%s']" % r, "[data-message-role='%s']" % r]

BUILTIN = {
    "chatgpt": {"name": "ChatGPT", "hosts": ["chatgpt.com"], "verified": False,
                "new_chat": [r"^/(\?.*)?$", r"^/g/[^/]+/?(\?.*)?$"], "chat": [r"^/c/[\w-]+", r"^/g/[^/]+/c/[\w-]+"],
                "composer": ["#prompt-textarea", "form textarea", "[contenteditable='true']"],
                "stop": ["button[data-testid='stop-button']", "button[aria-label='Stop']",
                         "button[aria-label='Stop generating']", "button[aria-label='停止']",
                         "button[aria-label='停止生成']"],
                "user": _ROLE("user"), "assistant": _ROLE("assistant")},
    "muse": {"name": "Muse", "hosts": ["muse.ai"], "verified": False,
             "new_chat": [r"^/(new|chat)?/?(\?.*)?$"], "chat": [r"^/(chat|c)/[\w-]+"],
             "composer": ["textarea", "[contenteditable='true']"],
             "stop": ["button[aria-label='Stop']", "button[aria-label='停止']"],
             "user": _ROLE("user"), "assistant": _ROLE("assistant")},
    "claude": {"name": "Claude", "hosts": ["claude.ai"], "verified": False,
               "new_chat": [r"^/new/?(\?.*)?$", r"^/(\?.*)?$"], "chat": [r"^/chat/[\w-]+"],
               "composer": ["div[contenteditable='true'].ProseMirror", "[contenteditable='true']"],
               "stop": ["button[aria-label='Stop response']", "[data-is-streaming='true']"],
               "user": ["[data-testid='user-message']"], "assistant": [".font-claude-response"]},
    "gemini": {"name": "Gemini", "hosts": ["gemini.google.com"], "verified": False,
               "new_chat": [r"^/app/?(\?.*)?$", r"^/(\?.*)?$"], "chat": [r"^/app/[0-9a-f]{8,}"],
               "composer": ["rich-textarea [contenteditable='true']", "[contenteditable='true']"],
               "stop": ["button[aria-label='Stop response']"],
               "user": ["user-query"], "assistant": ["model-response"]},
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


def platform_for_url(platforms, url):
    host = (url.split("/")[2] if url.count("/") >= 2 else "").split(":")[0]
    for key, cfg in platforms.items():
        if any(host == h or host.endswith("." + h) for h in cfg.get("hosts", [])):
            return key
    return None


def split_url(url):
    m = re.match(r"^(https?)://([^/?#]+)(.*)$", url or "")
    if not m:
        return None, None
    return m.group(1) + "://" + m.group(2), (m.group(3) or "/")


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


_COMMON = """
  const q = (sels) => { for (const s of sels) { const e = document.querySelector(s); if (e) return e; } return null; };
  const turns = (sels) => { const seen = new Set(); const out = [];
    for (const s of sels) for (const e of document.querySelectorAll(s)) if (!seen.has(e)) { seen.add(e); out.push(e); }
    return out.sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) ? -1 : 1); };
  const text = (e) => (e.innerText || e.textContent || '').trim();
"""


def _fn(cfg, body, arg=None):
    """The relay's own text is embedded as a JSON string literal (evaluate_script's args are
    element uids, not values)."""
    return ("() => {\n  const arg = %s, COMPOSER = %s, STOP = %s, USER = %s, ASSISTANT = %s;%s%s\n}"
            % (json.dumps(arg), json.dumps(cfg["composer"]), json.dumps(cfg["stop"]), json.dumps(cfg["user"]),
               json.dumps(cfg["assistant"]), _COMMON, body))


def probe(cfg, arg=None):
    return _fn(cfg, """
  const c = q(COMPOSER);
  return {ok: !!c, composer_found: !!c, document_readiness_verified: document.readyState === 'complete',
          streaming: !!q(STOP), origin: location.origin};""")


def insert(cfg, arg):
    """Put the relay's text into an EMPTY composer (refuse while a reply streams). Uses the
    browser's own editing command, so multi-line text is not submitted early."""
    return _fn(cfg, """
  const c = q(COMPOSER);
  if (!c) return {ok: false, error: 'composer_not_found'};
  if (q(STOP)) return {ok: false, error: 'reply_in_progress'};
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
  return {ok: !!val().trim(), user_turns: turns(USER).length, origin: location.origin};""", arg)


def state(cfg, arg=None):
    """The last user turn and the assistant turn after it (if any)."""
    return _fn(cfg, """
  const us = turns(USER), as = turns(ASSISTANT);
  const lastUser = us.length ? us[us.length - 1] : null;
  let reply = null;
  if (lastUser) for (const a of as) if (lastUser.compareDocumentPosition(a) & Node.DOCUMENT_POSITION_FOLLOWING) reply = a;
  const c = q(COMPOSER);
  return {user_turns: us.length, last_user: lastUser ? text(lastUser) : null,
          reply: reply ? text(reply) : null, streaming: !!q(STOP),
          composer_empty: !c || !((c.value !== undefined ? c.value : text(c)) || '').trim(), origin: location.origin};""")
