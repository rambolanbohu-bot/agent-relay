# Agent Relay — CHANGELOG

## 2.0.0 — 2026-12-06

First formal release of Agent Relay V2, a real-time two-AI meeting console. Source commit
`e9c388b8fd70850b99c0281b292a9ef7624d561a` (branch `dev/agent-relay-v2-rc15-reliability`).
V2 replaces the V1 Chrome extension + Native Messaging Host transport (RC14) with the official
Chrome DevTools MCP server driving your own signed-in Chrome.

Acceptance: the user's real-use acceptance on Windows passed. The full T01–T18 real-machine
checklist (`docs/RC15-RELIABILITY-REPORT.md`, section 5) has **not** been signed off item by
item. See `KNOWN-LIMITATIONS.md`.

### Meetings
- Real-time group chat between two AIs (ChatGPT and Muse) and you, led by a host AI. Messages
  are numbered and forwarded as original text with the real sender; each AI only receives what
  is new for it. No fixed rounds, no copy-paste.
- Per-AI queues; you can write to both or `@Name`, pause / continue, change goal or host,
  replace a member, request a stage summary or the final plan, end and reopen meetings.
- Host commands (`/summary`, `/artifact`, `/topic`, `/close`, `/final`) save versioned
  outcomes with copy, MD/TXT export and approval. Budgets for message length, count, time
  and AI-to-AI streaks, with **Continue**.
- Five modes (free discussion, brainstorm, debate, independent review, custom) plus
  per-meeting rules.
- History, full-text search (SQLite FTS5, Chinese substrings), export; append-only ledger
  with recovery after restart.

### Browser and delivery
- Runs over chrome-devtools-mcp 1.15.0 in background tabs: no mouse, no OS keyboard input,
  no window raising, no switching of the visible tab. Chrome's own "Allow" prompt is kept.
- Auto-connect and optional headless Chrome start; page readiness and sign-in status per AI.
- Sending in four stages (check box, fill, verify, submit) bound to one uniquely identified
  message box; waits for the site's own send button and never falls back to Enter silently.
- Delivery confirmed as a new user message of ours (message id / changed newest message);
  automatic background verification for up to 5 minutes; nothing is re-sent without proof
  that it was not sent.
- Multi-signal reply completion; verified session restore; content-free diagnostics.
- One console per data folder and exclusive port; version check of the open page.

### Attachments
- Images and files per target AI (all or `@AI`), with a per-platform capability table and
  a 20 MB per-file limit. Real conversion without renaming: AVIF/WebP → PNG in Chrome,
  HEIC/HEIF → JPEG with optional pillow-heif. Per-AI status; a failed upload blocks only that
  AI's message.

### Reliability fixes from real Windows use (RC15)
- AR-FIX-001: an unexpected error in one AI no longer pauses the whole meeting; it marks only
  that AI (`internal_error` with stage and type). Meeting pauses carry a specific reason.
- AR-FIX-002: new meetings check each AI's message box first; Agent Relay's own leftover text
  is saved and cleared, unknown text or attachments stop the start until you confirm.
- AR-FIX-003: attachment capability table, size limits, target selection and conversion
  (see above).
- AR-FIX-004: page answers are decoded with `json.JSONDecoder.raw_decode` from the ```json
  fence. Before, a ``` inside chat Markdown cut the answer short and raised
  "JSONDecodeError: Unterminated string". Read-only page scripts get one bounded retry;
  scripts that change the page are never retried.

### Package
- Windows ZIP with `start.bat`, the bundled MCP server (no `npm ci` needed), English and
  Chinese instructions, dependency list, licenses, this changelog, known limitations and
  SHA-256 checksums. Requires Python 3.11+, Node.js 20.19+ and Chrome 144+.

## Earlier versions

V1 release candidates up to `v1.0.0-rc14-v6` are documented in the repository's
`docs/CHANGELOG.md`.
