"""Fixed page scripts the MCP transport runs with evaluate_script.

Selectors are taken unchanged from transport/extension/content.js (Candidate 8), the
project's existing knowledge of the two sites. They are UNVERIFIED on the current
real ChatGPT / Muse pages. Each script reads only the current chat's message turns
and composer: never the sidebar, other tabs, cookies, storage or credentials.
The only argument passed in is the text this relay itself sent.
"""
import json

SITES = {
    "chatgpt": {
        "composer": ["#prompt-textarea", "form textarea", "[contenteditable='true']"],
        "stop": ["button[data-testid='stop-button']", "button[aria-label='Stop']",
                 "button[aria-label='Stop generating']", "button[aria-label='停止']",
                 "button[aria-label='停止生成']"],
    },
    "muse": {
        "composer": ["textarea", "[contenteditable='true']"],
        "stop": ["button[aria-label='Stop']", "button[aria-label='停止']"],
    },
}
USER = ["[data-message-author-role='user']", "[data-author-role='user']", "[data-role='user']",
        "[data-sender='user']", "[data-conversation-role='user']", "[data-message-role='user']"]
ASSISTANT = ["[data-message-author-role='assistant']", "[data-author-role='assistant']",
             "[data-role='assistant']", "[data-sender='assistant']",
             "[data-conversation-role='assistant']", "[data-message-role='assistant']"]

_COMMON = """
  const q = (sels) => { for (const s of sels) { const e = document.querySelector(s); if (e) return e; } return null; };
  const turns = (sels) => { const seen = new Set(); const out = [];
    for (const s of sels) for (const e of document.querySelectorAll(s)) if (!seen.has(e)) { seen.add(e); out.push(e); }
    return out.sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) ? -1 : 1); };
  const text = (e) => (e.innerText || e.textContent || '').trim();
"""


def _fn(site, body):
    cfg = SITES[site]
    return ("(sent) => {\n  const COMPOSER = %s, STOP = %s, USER = %s, ASSISTANT = %s;%s%s\n}"
            % (json.dumps(cfg["composer"]), json.dumps(cfg["stop"]), json.dumps(USER),
               json.dumps(ASSISTANT), _COMMON, body))


def probe(site):
    """Composer present and document ready (health / Muse preflight)."""
    return _fn(site, """
  const c = q(COMPOSER);
  return {ok: !!c, composer_found: !!c, document_readiness_verified: document.readyState === 'complete',
          streaming: !!q(STOP), origin: location.origin};""")


def focus(site):
    """Focus an empty composer; refuse while a reply is streaming or the composer holds text."""
    return _fn(site, """
  const c = q(COMPOSER);
  if (!c) return {ok: false, error: 'composer_not_found'};
  if (q(STOP)) return {ok: false, error: 'reply_in_progress'};
  const v = c.value !== undefined ? c.value : text(c);
  if (v && v.trim()) return {ok: false, error: 'composer_not_empty'};
  c.focus();
  return {ok: document.activeElement === c || c.contains(document.activeElement),
          user_turns: turns(USER).length, origin: location.origin};""")


def state(site):
    """The last user turn and the assistant turn after it (if any)."""
    return _fn(site, """
  const us = turns(USER), as = turns(ASSISTANT);
  const lastUser = us.length ? us[us.length - 1] : null;
  let reply = null;
  if (lastUser) for (const a of as) if (lastUser.compareDocumentPosition(a) & Node.DOCUMENT_POSITION_FOLLOWING) reply = a;
  return {user_turns: us.length, last_user: lastUser ? text(lastUser) : null,
          reply: reply ? text(reply) : null, streaming: !!q(STOP), origin: location.origin};""")
