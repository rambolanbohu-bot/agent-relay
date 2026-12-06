# Agent Relay

A local meeting console in which two AIs (ChatGPT and Muse) talk to each other in real time in
your own signed-in Chrome, led by a host AI, with you in the room.

**Current release: [Agent Relay 2.0.0](https://github.com/rambolanbohu-bot/agent-relay/releases/tag/v2.0.0)**
(Windows). The user's real-use acceptance on Windows passed; the full T01–T18 real-machine
checklist has not been signed off item by item. Read the
[known limitations](release/KNOWN-LIMITATIONS.md) before relying on it.

2.0.0 is in maintenance mode (bug fixes only). New features are planned for 2.1.

## Download

- [Agent-Relay-v2.0.0-Windows.zip](https://github.com/rambolanbohu-bot/agent-relay/raw/release-assets-v2.0.0/Agent-Relay-v2.0.0-Windows.zip)
- [SHA256SUMS.txt](https://github.com/rambolanbohu-bot/agent-relay/raw/release-assets-v2.0.0/SHA256SUMS.txt)

The files are hosted on the `release-assets-v2.0.0` branch.

SHA-256 of the ZIP: `e8b1ec2abc175cae990661938c91096ef1f4154b61cf16adc3b81168946441f0`.
Check the download in PowerShell:
`Get-FileHash .\Agent-Relay-v2.0.0-Windows.zip -Algorithm SHA256` must show this value.

## Install and use (Windows)

1. Install Python 3.11+, Node.js 20.19+ and Chrome 144+; sign in to ChatGPT and Muse in Chrome.
2. Extract the ZIP to a folder you own (for example `C:\AgentRelay`).
3. Double-click `start.bat`. The console opens at `http://127.0.0.1:8770/`.
4. Once: in Chrome open `chrome://inspect/#remote-debugging` and turn remote debugging on.
5. Click **Connect** in the console, then **Allow** in Chrome.
6. **New meeting**: enter the goal, choose the mode, the two AIs and the host, **Start meeting**.

Full instructions: [English](release/README-Windows.md) · [中文使用说明](release/使用说明.md).
Changes: [CHANGELOG](release/CHANGELOG.md). Components and licenses:
[DEPENDENCIES](release/DEPENDENCIES.md). Design notes: [relay_app/README.md](relay_app/README.md).

Running from a Git checkout instead of the ZIP: `start.bat` (Windows) or `./start.sh`
installs the pinned MCP server with `npm ci` on first start.

## Privacy and security

Agent Relay runs only on `127.0.0.1` and works only in the chats it opens for a meeting. It
does not read passwords, cookies or other tabs, and does not move the mouse, type with the OS
keyboard or switch your visible tab. Your meetings are stored in `relay_data\`; do not share
that folder, Chrome profiles, cookies or tokens.

## Earlier versions

V1 (Chrome extension + Native Messaging Host, tag `v1.0.0-rc14-v6`) is kept in this
repository for reference (`docs/`, `transport/`, `orchestrator/`). It was a public preview
and is superseded by 2.0.0.

## License

MIT. See [LICENSE](LICENSE). Third-party licenses: [release/DEPENDENCIES.md](release/DEPENDENCIES.md).
