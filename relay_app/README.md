# Agent Relay V2 — real-time AI meetings

A local group chat in which two AIs (phase 1: ChatGPT and Muse) talk to each other in real
time, led by a host AI, with you in the room. Agent Relay forwards each message as its
original text with its real sender; there are no fixed rounds and no copy-paste.

Status: **released as Agent Relay 2.0.0** (tag `v2.0.0`; application code from commit
`e9c388b`). The user's real-use acceptance on Windows passed; the full T01–T18 checklist has
not been signed off item by item (see `KNOWN-LIMITATIONS.md` in the release package).
Automated tests use real Chrome + the real chrome-devtools-mcp against synthetic local pages.

## Start

1. Install **Python 3.11+** and **Node.js 20.19+**.
2. Windows: double-click `start.bat`. macOS/Linux: `./start.sh`. The first start installs the
   pinned official Chrome DevTools MCP server 1.15.0 (`npm ci`); the console opens at
   `http://127.0.0.1:8770/`.
3. Once: in Chrome 144+ open `chrome://inspect/#remote-debugging`, turn remote debugging on,
   and sign in to ChatGPT and Muse in that (your normal) Chrome.
4. Click **Connect**, then **Allow** in Chrome. From then on the console connects by itself
   at start (Settings → "Connect automatically"); if Chrome is not running it is started
   without a window and connected (Settings → "Start Chrome"). Chrome's own permission prompt
   is never bypassed.
5. **New meeting**: enter the goal, pick the mode, the two AIs and the host, **Start meeting**.
   Agent Relay opens a new background chat for each AI and asks the host to open.

The new-meeting page shows, per AI, whether its site is open and signed in. ChatGPT and Muse
profiles are created on first start (`https://chatgpt.com/`,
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
- Host commands (first line of the host's reply only; the host is the AI whose bound tab the
  reply came from, never a name in the text): `/summary`, `/artifact
  plan|tasks|checklist|review Title`, `/topic Title`, `/close`, `/final`. They save versioned outcomes (Outcomes panel:
  copy, MD/TXT export, link to the source message, approve) and `/final` ends the meeting.
  A member's command is ignored and logged.
- Budget (defaults, editable): about 500 characters per AI message (by prompt; nothing is
  truncated), 20 AI messages, 15 minutes, 10 AI-to-AI messages in a row. At a limit the AI-to-AI
  exchange pauses; your messages and summary/final requests still go through; **Continue**
  adds 10 messages / 10 minutes.
- Five modes are prompt rules: free discussion (default), brainstorm, debate, independent
  review, custom; any meeting can add its own extra rules.
- Attachments: the composer's **Attach** uploads a file once; each AI receives it in its own
  chat (MCP `upload_file` on the chat's own file input, no file dialog) with its own status
  (uploaded / sent / failed / not accepted by the platform). Failures are written into the
  message itself. Files are stored under `relay_data/attachments/` and never opened or run.

## Delivery confirmation

After a submit, the chat must show our text as its newest user message within 20 s
(whitespace, line breaks, invisible characters and a shortened long bubble are tolerated).
If not, the AI shows "checking delivery" and Agent Relay keeps checking the chat itself for up
to 5 minutes, reading only: our text as the newest user message after the turn count seen
before submitting -> delivered (ledger `send_reconciled`, reason "verified automatically");
no new user message and the message box still holds exactly our text -> proven not sent, the
box is emptied and the delivery is queued again. An emptied message box alone is never proof,
and nothing is re-sent while the outcome is unknown. Only if 5 minutes do not decide is the
user asked. Every step is in Settings -> Diagnostics (`delivery_log`, content-free).

## Start-up and versions

One console per data folder (OS file lock) and exclusive use of the port on Windows (a second
process can no longer bind the same port). At start the port is checked: the same version and
data folder already running -> that console is opened; another Agent Relay -> its version,
folder and process are shown and it is stopped only if you answer "y" and its command line is
relay_app; any other application on the port is never touched. The backend version is shown
at the bottom left; a page from another version asks to be reloaded.

## Background operation

Agent Relay never moves the mouse, never sends OS keyboard input, never raises a window and
never switches the tab you are looking at. All page work is CDP through the official MCP
server, addressed to one tab: `evaluate_script`, `press_key` (a CDP key event for that tab),
`new_page` with `background: true`, `take_snapshot` + `upload_file` for attachments. The MCP
server emulates focus for background tabs. `select_page`, clicks and desktop-input libraries
are not used (enforced by `test_browser.B9`). Minimised / covered Chrome windows must be
checked on Windows (ACCEPTANCE-V2.md, section C).

## Platforms

ChatGPT and Muse use the live page selectors from the Business Windows patch (ChatGPT visible
message bodies, two-answer choice detection, Muse "You:" label, exact composer check,
"unsupported page" = definitely not sent, verified second URL redirect of a new ChatGPT chat).
Gemini uses the patch's strict composer and Fast-model check. Claude and Grok are reserved
(unverified selectors). Settings → "Add a compatible new platform page" checks an open chat
with a similar template and saves it as a new AI.

## Records

- `relay_data/orchestrator/state/discussion.jsonl` is the authoritative append-only ledger
  (Candidate 8 format: send transactions, consumptions, messages, plus `user_input`,
  `meeting_event`, `artifact`, `artifact_approval`).
- `relay_data/meetings/M-*.json` holds the meeting state (queues, delivery states, bindings).
- Long originals (final plans over 8000 characters) are kept in full: the console raises the
  ledger's per-record cap for its own process (the Candidate 8 core default is unchanged);
  restart, Recover, search and export read the full text (`test_meeting.M16`).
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
AI's own new-chat or conversation URL), `take_snapshot` / `upload_file` (attachments only; the
snapshot text is not stored). AI text never controls Agent Relay beyond the host
commands above. No passwords, cookies or other tabs are read.

## Tests (development aids, not real-site evidence)

    python -m unittest relay_app.tests.test_meeting relay_app.tests.test_browser
    python relay_app/tests/e2e_chrome.py --chrome <chrome> [--out <dir>]

`engine.py` (the V1 round engine) and its tests are kept for reference; the console no
longer uses it.
