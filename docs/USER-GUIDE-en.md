# Agent Relay user guide (RC15 Candidate 6)

Agent Relay passes messages between Muse and ChatGPT in **your own Chrome**. You use your browser and log in as usual; Agent Relay only reads from or sends to the two chats you explicitly authorize.

You do **not** need a separate "clean Chrome", MCP, tab ids, ports, the Native Host or the debugging protocol, and you never give anyone your password, cookies or chat links.

## 1. Install

1. Get the package and its `.sha256` value and check it first:

   ```powershell
   (Get-FileHash ".\package.zip" -Algorithm SHA256).Hash
   ```
   Stop if it differs from the release notes.
2. Unzip and double-click `install.bat`. The default location is `%USERPROFILE%\agent-relay-skill`. The installer shows a one-time approval PIN: keep it to yourself and never paste it into an AI chat.
3. Open `chrome://extensions`, turn on Developer mode, click "Load unpacked" and choose the `transport\extension` folder of the installation. Check that **Agent Relay Browser Adapter 1.0.6** is enabled.
4. Pin the extension icon to the toolbar (puzzle icon → pin).
5. Use **one Chrome profile** with Agent Relay at a time (your normal profile is fine). If the extension is loaded in a second profile, only the first one that connects can relay.

## 2. Log in yourself

Open and log in to ChatGPT and Muse the way you normally do. Agent Relay never logs in for you and never reads login data.

## 3. Choose the chats and authorize them

1. In ChatGPT open **the chat that should take part**. It must be an existing chat whose address contains a chat id (`chatgpt.com/c/...`). A brand-new chat page (`chatgpt.com/`) cannot be authorized: send the first message yourself, wait until the address shows the chat id, then authorize. On Muse, open the specific chat; the start page cannot be authorized.
2. Click the Agent Relay icon. The popup says "This tab: a ChatGPT chat, can be authorized".
3. Click **Authorize this chat**. The popup first says "Authorizing…", then "Authorized. Authorizing never sends a message by itself." If you press Stop or Revoke meanwhile, or switch chats, it says "Authorization cancelled" and nothing is authorized; just authorize again.
4. Do the same in the Muse chat that should take part.

The popup shows whether ChatGPT and Muse are authorized and the collaboration status. Other ChatGPT or Muse chats and other websites are never read.

## 4. Start the collaboration

Authorizing only permits; it sends nothing. Start the collaboration from the usual entry: a Muse session with local tool access (or an operator) starts the Agent Relay discussion, for example:

```powershell
$root = Join-Path $env:USERPROFILE 'agent-relay-skill'
py -3 "$root\orchestrator\run.py" --skill-root "$root" create --topic "topic" --mode discussion
```

Then follow the coordinator's next-step instructions. Agent Relay only relays the new reply to a message it sent itself; the existing history of the chat is never relayed.

**Do not type messages yourself into an authorized chat while the collaboration runs**, or a reply may not be attributable.

## 5. Pause, stop, revoke

In the popup:

- **Pause collaboration**: nothing is sent or read until you click "Resume collaboration".
- **Revoke this chat**: on the authorized chat page; that chat is no longer read or sent to.
- **Stop collaboration (revoke all)**: both authorizations end.

The coordinator's own pause still works: `run.py pause --project-id <project id>`.

An authorization also ends by itself, and you authorize again, when you switch to another chat (even inside the same tab, before the page finished loading), close the tab, reload the page, leave ChatGPT/Muse, restart the browser, reload the extension, or after 12 hours. Agent Relay never moves to another chat on its own.

## 6. Human checks (e.g. Cloudflare)

If a page asks you to prove you are human, **complete it yourself on the page**. Agent Relay does not and may not click captchas or bypass checks. The collaboration waits; if the page reloaded, authorize the chat again.

## 7. UNCERTAIN

"UNCERTAIN" means Agent Relay cannot confirm whether a message was sent (for example you revoked or switched chats at the moment of sending, or the local component restarted while a message was being sent). It stops and **never resends automatically**. Check whether the message is in the chat, then reconcile as the coordinator says: `run.py reconcile --project-id <project id>`.

## 8. Exit, uninstall, roll back

- **Exit**: click "Stop collaboration (revoke all)" or close the browser.
- **Uninstall**: run `uninstall.bat` in the installation (you may keep the discussion records), then remove the extension in `chrome://extensions`.
- **Roll back**: uninstall this version, then install the older one as its instructions say. Older versions have no authorization popup and pick the only chat tab automatically; do not use them in your everyday browser.

## 9. Privacy

- In pages you did not authorize, Agent Relay does not observe, read, hash, cache or forward any chat content.
- Authorizations live only in browser memory and disappear when the browser closes; chat addresses are never logged or uploaded.
- The extension asks for three permissions only (`nativeMessaging`, `tabs`, `storage`) on chatgpt.com and muse.ai.

Advanced diagnostics (MCP, the controlled test browser) are developer documents under `experimental/`; normal use does not need them.
