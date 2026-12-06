"""Two local test chats (ChatGPT-like and Muse-like) plus a private chat that must never
be read. Same DOM conventions as the real sites as far as content.js knows them
(data-message-author-role, a composer, a stop button while a reply streams).
The "assistant" is deterministic and streams its reply over ~2 s.

    python synthetic_sites.py --port 8765
Pages: /chatgpt/c/test-chat-1, /muse/chat/test-chat-2, /chatgpt/c/private-other-chat
Synthetic data only.
"""
import argparse
import http.server
import threading

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>%(title)s</title></head><body>
<nav id="sidebar"><a>PRIVATE-SIDEBAR-TITLE-DO-NOT-READ</a></nav>
<main id="thread">%(seed)s</main>
<form id="f"><textarea id="prompt-textarea"></textarea></form>
<script>
const KIND = %(kind)r, thread = document.getElementById('thread'), box = document.getElementById('prompt-textarea');
let n = 0;
function turn(role, text) { const d = document.createElement('div'); d.setAttribute('data-message-author-role', role);
  d.textContent = text; thread.appendChild(d); return d; }
function answer(prompt) {
  n += 1;
  const full = KIND === 'chatgpt'
    ? (n === 1 ? 'TASK 1: list three prime numbers.' : 'TASK ' + n + ': next step after [' + prompt.slice(0, 60) + ']')
    : 'RESULT from Muse for [' + prompt.slice(0, 60) + ']: done.';
  const stop = document.createElement('button'); stop.setAttribute('data-testid', 'stop-button');
  stop.setAttribute('aria-label', 'Stop'); stop.textContent = 'Stop'; document.getElementById('f').appendChild(stop);
  const out = turn('assistant', ''); const words = full.split(' '); let i = 0;
  const t = setInterval(() => { i += 1; out.textContent = words.slice(0, i).join(' ');
    if (i >= words.length) { clearInterval(t); stop.remove(); } }, 2000 / words.length);
}
box.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); const v = box.value.trim(); if (!v) return;
    box.value = ''; turn('user', v); setTimeout(() => answer(v), 300); } });
</script></body></html>"""

PAGES = {
    "/chatgpt/c/test-chat-1": dict(title="ChatGPT test chat", kind="chatgpt", seed=""),
    "/muse/chat/test-chat-2": dict(title="Muse test chat", kind="muse", seed=""),
    "/chatgpt/c/private-other-chat": dict(
        title="PRIVATE-TAB-TITLE", kind="chatgpt",
        seed='<div data-message-author-role="user">PRIVATE-OTHER-CHAT-CONTENT-DO-NOT-READ</div>'),
}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        page = PAGES.get(self.path)
        body = (PAGE % page).encode("utf-8") if page else b"not found"
        self.send_response(200 if page else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def serve(port):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    serve(ap.parse_args().port)
    threading.Event().wait()
