# Agent Relay 2.0.0 for Windows

Agent Relay is a local meeting console in which two AIs (ChatGPT and Muse) talk to each other
in real time in your own signed-in Chrome, led by a host AI, with you in the room. Each message
is forwarded as its original text with its real sender. Everything runs on your computer
(`127.0.0.1`); nothing is sent anywhere except to the chat pages you already use.

中文说明见 `使用说明.md`.

## Requirements

- Windows 10 or 11
- Python 3.11 or newer (https://www.python.org; tick "Add python.exe to PATH" or use the `py` launcher)
- Node.js 20.19 or newer (https://nodejs.org)
- Google Chrome 144 or newer, signed in to ChatGPT and Muse

The official Chrome DevTools MCP server 1.15.0 is already included
(`relay_app\node_modules\chrome-devtools-mcp`), so no `npm install` is needed and no other
software is installed.

## Install

1. Check the download: in PowerShell run
   `Get-FileHash .\Agent-Relay-v2.0.0-Windows.zip -Algorithm SHA256`
   and compare it with `SHA256SUMS.txt` on the GitHub release page.
2. Right-click the ZIP → Properties → tick **Unblock** if shown → OK.
3. Extract it to a folder you own, for example `C:\AgentRelay`. Avoid `Program Files`.
4. Your meetings are stored in `relay_data\` inside that folder. To update later, close the
   console, extract the new version to a new folder and copy `relay_data\` across.

## Start

1. Double-click `start.bat`. The console opens at `http://127.0.0.1:8770/`.
   Keep the black window open while you use it; closing it stops the console.
2. Once: in Chrome open `chrome://inspect/#remote-debugging` and turn remote debugging on.
3. In the console click **Connect**, then click **Allow** in Chrome's prompt. Chrome may ask
   again for each new connection; this prompt is Chrome's own and is never bypassed.
4. **New meeting**: enter the goal, choose the mode, the two AIs and the host, then
   **Start meeting**. Agent Relay opens a new background chat for each AI.

During a meeting you can write to both AIs or to one (`@Name`), pause and continue, change the
host or goal, attach images and files, ask for a stage summary or the final plan, and end the
meeting. Meeting history, full-text search, saved outcomes and Markdown/TXT export are available in
the console.

Agent Relay does not move the mouse, type with the OS keyboard, raise windows or switch the tab
you are looking at. It does not read passwords, cookies or other tabs.

## Files in this package

| Path | Content |
|---|---|
| `start.bat` | One-click start |
| `relay_app\` | The console (Python, standard library only) and its web page |
| `relay_app\node_modules\chrome-devtools-mcp\` | Official Chrome DevTools MCP server 1.15.0 |
| `orchestrator\`, `transport\adapter.py`, `experimental\rc15-devtools\` | Ledger, lock and DevTools helpers used by the console |
| `CHANGELOG.md`, `KNOWN-LIMITATIONS.md`, `DEPENDENCIES.md` | Release notes, limits, third-party components |
| `licenses\`, `LICENSE` | Licenses (Agent Relay: MIT) |
| `docs\` | Detailed design notes and the Windows acceptance checklists |
| `VERSION.txt`, `SHA256SUMS.txt` | Version and source commit; file checksums |

`SHA256SUMS.txt` inside the package lists the SHA-256 of every other file in it.

## Troubleshooting

- "Node.js 20.19 or newer is required": install Node.js, then start again.
- The console says another Agent Relay is using the port: answer `y` only if it is your old
  Agent Relay window; any other program on the port is never touched.
- An AI shows a problem (for example its message box still holds text, or delivery is being
  checked): the reason and a recovery button are shown on that AI; the other AI keeps going.
- Settings → Diagnostics shows content-free logs to attach to a bug report. Do not post your
  `relay_data` folder; it contains your meetings.

Read `KNOWN-LIMITATIONS.md` before relying on Agent Relay for important work.
