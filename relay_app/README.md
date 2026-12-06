# Agent Relay V2 — real-time AI meetings

A local group chat in which two AIs (phase 1: ChatGPT and Muse) talk to each other in real
time, led by a host AI, with you in the room. Agent Relay forwards each message as its
original text with its real sender; there are no fixed rounds and no copy-paste.

Status: development branch `dev/agent-relay-v2` (V2-A). **Not released; Production
Release: HOLD.** Tested only with real Chrome + the real chrome-devtools-mcp against
synthetic local pages; real ChatGPT / Muse acceptance is still open.

## Start

1. Install **Python 3.11+** and **Node.js 20.19+**.
2. Windows: double-click `start.bat`. macOS/Linux: `./start.sh`. The first start installs the
   pinned official Chrome DevTools MCP server 1.15.0 (`npm ci`); the console opens at
   `http://127.0.0.1:8770/`.
3. Once: in Chrome 144+ open `chrome://inspect/#remote-debugging`, turn remote debugging on,
   and sign in to ChatGPT and Muse in that (your normal) Chrome.
4. Click **Connect**, then **Allow** in Chrome. From then on the console connects by itself
   at start (Settings → "Connect automatically").
5. **New meeting**: enter the goal, pick the mode, the two AIs and the host, **Start meeting**.
   Agent Relay opens a new background chat for each AI and asks the host to open.

ChatGPT and Muse profiles are created on first start (`https://chatgpt.com/`,
`https://muse.ai/`; edit them in Settings if your Muse address differs). The ChatGPT model
is only read, never switched: if it is not Instant, the meeting shows a warning.

## How a meeting works

- Every message gets a number `#n`. An AI reply is forwarded to the other AI as
  `【#n ChatGPT（主持人）· 10:02】` + the original text. An AI only receives what is new for
  it; the first delivery adds a short intro (goal, participants, roles, mode, length rule; the
  host also gets its commands).
- Each AI has its own queue. While it is replying, new messages wait (shown as *queued*,
  never as delivered); when it is free they go out together, one header per message.
- *Delivered* means the chat page shows the text as its last user message. If that cannot be
  confirmed, only that AI is frozen and you are asked whether it arrived; nothing is re-sent
  automatically. A definite "not sent" goes back to the queue.
- You can speak at any time (to both, or `@Name` for one), change the goal, change the host,
  replace a member (history kept; the newcomer gets the latest originals), pause / resume
  (a reply already being written is still recorded), ask for a **stage summary** or the
  **final plan**, end and reopen.
- Host commands (first line of the host's reply only): `/summary`, `/artifact
  plan|tasks|checklist|review Title`, `/final`. They save versioned outcomes (Outcomes panel:
  copy, MD/TXT export, link to the source message, approve) and `/final` ends the meeting.
  A member's command is ignored and logged.
- Budget (defaults, editable): about 500 characters per AI message (by prompt; nothing is
  truncated), 20 AI messages, 15 minutes, 10 AI-to-AI messages in a row. At a limit the AI-to-AI
  exchange pauses; your messages and summary/final requests still go through; **Continue**
  adds 10 messages / 10 minutes.
- Five modes are prompt rules: free discussion (default), brainstorm, debate, independent
  review, custom.

## Records

- `relay_data/orchestrator/state/discussion.jsonl` is the authoritative append-only ledger
  (Candidate 8 format: send transactions, consumptions, messages, plus `user_input`,
  `meeting_event`, `artifact`, `artifact_approval`).
- `relay_data/meetings/M-*.json` holds the meeting state (queues, delivery states, bindings).
- `relay_data/index.sqlite` is the full-text index (SQLite FTS5 trigram, Chinese
  substrings); delete it and it is rebuilt from the ledger.
- Continuing a meeting reopens its own chats. If a chat cannot be opened, the AI is marked
  *chat unavailable*; **Rebuild in a new chat** sends the latest originals, labelled as rebuilt.
- After a restart, running meetings are paused; a delivery interrupted mid-send is settled
  from the ledger (delivered / unconfirmed / back to the queue).

## Security

Local only (`127.0.0.1`, per-start token on every change, Host check), telemetry off
(`--no-usage-statistics --no-performance-crux`). MCP tools used: `list_pages`,
`evaluate_script` (fixed page scripts only), `press_key`, `new_page` (background tab, only the
AI's own new-chat or conversation URL). AI text never controls Agent Relay beyond the host
commands above. No passwords, cookies or other tabs are read.

## Tests (development aids, not real-site evidence)

    python -m unittest relay_app.tests.test_meeting relay_app.tests.test_browser
    python relay_app/tests/e2e_chrome.py --chrome <chrome> [--out <dir>]

`engine.py` (the V1 round engine) and its tests are kept for reference; the console no
longer uses it.
