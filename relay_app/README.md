# Agent Relay — multi-agent collaboration console

Choose agents → enter a question → choose a mode → start → read the final solution.
Agent Relay passes the work between AI chats you already use in your own Chrome (ChatGPT, Muse,
Claude, Gemini, several chats of the same service, …). It runs the discussion rounds itself:
independent proposals, then cross-critique and revision, then one combined final answer.
You no longer copy and paste between the chats.

Status: development build on branch `dev/agent-relay-oss-first`. **Not released; Production
Release: HOLD.**

## Start

1. Install **Python 3.11+** and **Node.js 20.19+**.
2. Windows: double-click `start.bat`. macOS/Linux: run `./start.sh`.
   The first start installs the pinned official Chrome DevTools MCP server (`npm ci`). The
   console then opens at `http://127.0.0.1:8770/`.
3. In Chrome 144+, open `chrome://inspect/#remote-debugging` and turn remote debugging on.
   Click **Connect** in the console, then **Allow** in Chrome's dialog.
4. Open one **new, non-sensitive** chat per agent in Chrome. Under **Add / bind an agent**,
   click **Refresh tabs**, pick the chat, give the agent a name and an optional role, and save.
   Repeat for each agent.
5. Enter the question, pick the participants, the mode and the limits, then click **Start
   discussion**. You can use **Pause**, **Resume**, **End & synthesize**, **Stop** and **Add
   requirement** at any time. **Export Markdown** saves the result. **History** reopens
   earlier discussions; adding a requirement to a finished discussion continues it.

**Access notice:** while connected, the DevTools connection could control every tab of the
Chrome profile. Agent Relay itself only reads and writes in the chat tabs you bound, and only
with three tools. Click **Disconnect** when you are done.

## Identity and @ (since the first-experience fixes)

- Every message sent into a chat starts with a header: sender (always the Agent Relay
  coordinator, optionally "forwarding a question from X"), recipient `@Name (role)`, round,
  message type, the participant list, the question and the goal. Other agents' text is quoted
  with its real sender, e.g. `【ChatGPT Plus（总指挥） · 第1轮发言】`.
- A reply's sender is the bound chat it came from, never a name the model writes. The ledger
  records `sender`, `sender_name`, `sender_role`, `recipient`, `round`, `msg_type`,
  `asked_by`, `mentions` and `reply_to_nonce`; user input is a separate `user_input` record.
  The console, the history and the Markdown export show the same identities.
- **@:** an agent (or you, in the input bar) writes `@Name: question` or `@所有Agent` / `@All`.
  Only exact participant names count; anything else is ignored (for users it is refused). The
  next round then goes only to the @-mentioned agents (a directed round), with the question and
  the asker's latest position. Each pair of agents can forward at most 2 questions per
  discussion, and the round limit still applies, so @ ping-pong cannot loop. The first round of
  Independent review stays blind.
- **New-chat URLs:** a chat bound at a new-chat page (for example `https://chatgpt.com/`)
  gets a conversation URL after the first message. Agent Relay follows that change only in the
  same tab, only from a new-chat URL to a conversation URL on the same site that no other agent
  holds, and only if that tab's last user message is the text it just sent. Any other change is
  treated as a chat switch and refused.
- **Missing replies:** a missing reply pauses the discussion (Resume keeps waiting; nothing is
  re-sent). Only the user can remove an agent. A final solution needs at least two
  participants' replies.

## Models, quota and failing agents

- **Model:** Agent Relay never changes a chat's model and never asks for deeper reasoning. Before
  a start it reads each bound chat's model (ChatGPT: Instant expected). If it is not Instant or
  cannot be read, the console asks you to switch it yourself in that chat, or to confirm.
- **Quota, error banner, frozen chat:** detected in the chat (text outside the messages; only
  the reason is kept). That agent is paused: its completed replies are kept, nothing is
  retried or re-sent, and the reason is shown. The other agents keep working on everything
  that does not depend on it. The round is not counted as done: you Resume (after fixing the
  chat), Replace the agent with another registered one, or Remove it.
- **Unknown delivery:** affects that agent only. Others continue; the agent gets nothing more
  until you answer "arrived" / "did not arrive". Replacing it or changing the synthesizer is
  refused until then.
- **Final solution:** you choose who writes it, also mid-discussion. If that agent cannot
  continue, pick another: it writes the final from the discussion so far, with no re-discussion.
- **Default:** 2 rounds (adjustable).

## Modes

| Mode | What happens |
|---|---|
| Collaborative discussion | Independent proposals, then each agent reads the others' latest positions, adds what is missing, points out errors and risks, and revises. Stops early once every agent reports `STATUS: CONVERGED` |
| Multi-party debate | The same rounds, but agents challenge assumptions and logic and compare cost, risk and feasibility |
| Independent review | Round 1 is fully independent (nobody sees the others), round 2 is a cross-review, then synthesis |

The final solution is written by the chosen agent with fixed sections: recommended solution,
rationale, alternatives, risks and limitations, unresolved disagreements, next steps.
Agreement between agents is presented as agreement, not as proof.

**Token use:** each prompt carries the question, the goal, any new user requirements and the
**other agents' latest positions only** (cut at 1,800 characters each). It never carries the
full history, because each chat keeps its own context. Rounds stop at convergence, at the
round limit, at the time limit, or when you click End.

## Adding a platform

Add an entry to `relay_app/platforms.py` or `relay_data/platforms.json` with the allowed
hosts and the CSS selectors for the composer, the stop button, user turns and assistant
turns. No engine or transport change is needed. ChatGPT and Muse selectors come from the
Candidate 8 extension. Claude and Gemini are templates. **None of them has been verified on
today's real pages yet.**

## How it is built

| Part | Source |
|---|---|
| Browser control | **Reused:** official [ChromeDevTools/chrome-devtools-mcp](https://github.com/ChromeDevTools/chrome-devtools-mcp) 1.15.0 (Apache-2.0), pinned in `package.json` / `package-lock.json`, `--autoConnect`. Tools used: `list_pages`, `evaluate_script`, `press_key` |
| MCP client, tab-list parser | **Reused** from `experimental/rc15-devtools` (this repository) |
| Send/read transaction, one consumption per reply, project-wide recovery gate, append-only ledger, project lock | **Reused unchanged** from Candidate 8: `transport/adapter.py`, `orchestrator/file_log.py`, `orchestrator/locking.py`. The only change is in `file_log.py` (+11 lines): in multi-agent projects the expected sender of a reply is the agent, and sent messages come from `relay` |
| UI | **Reused:** [Pico CSS](https://picocss.com) 2.1.1 (MIT), [marked](https://github.com/markedjs/marked) 15.0.12 (MIT), [DOMPurify](https://github.com/cure53/DOMPurify) 3.5.1 (Apache-2.0 / MPL-2.0), vendored in `static/vendor/` with their licenses. Agent text is sanitized before display |
| Web server | Python standard library; 127.0.0.1 only; per-start token and Host check on every request |
| **Built** (no suitable open-source equivalent) | `engine.py` (modes, rounds, prompts, convergence, synthesis, interventions, recovery UI; 462 lines), `browser.py` (MCP ↔ Adapter envelope bridge with scope limits; 193), `platforms.py` (96), `registry.py` (54), `server.py` (163), UI (231) |

The old extension, Native Host, service worker and registry installer are not used here. They
stay in the repository history (Candidate 8) unchanged.

## Safety behaviour

- **Scope:** only the exact bound chat URL is used. A missing tab, a duplicate tab or a chat
  switched in the tab means the send is refused (`not sent`), never guessed. Only the three
  tools above are used. The tab picker lists AI-platform tabs only; titles and other URLs are
  never stored.
- **No duplicates, no cross-talk:** a reply counts only if the page's last user message is
  exactly the text Agent Relay sent to that agent. Each final reply is consumed once. A reply
  that is still being generated is never recorded.
- **Unknown send outcome:** the discussion stops and asks you whether the message arrived.
  It is never resent automatically.
- **Crash or restart:** progress is rebuilt from the ledger. A step that was done in the
  browser but not recorded blocks the discussion until you click **Recover**, which records
  it from the ledger's own record without sending or reading again. A running discussion is
  shown as paused after a restart.
- **No reply:** an agent that does not answer within the reply timeout (default 300 s)
  leaves the discussion; the others continue.
- **Limits:** at most 10 rounds and at most 240 minutes per discussion.

## Tests

```
python relay_app/tests/test_engine.py         # 9 tests, fake host
python relay_app/tests/test_browser.py        # 6 tests, fake MCP client
python relay_app/tests/e2e_chrome.py --chrome <chrome>   # real Chrome + real MCP, synthetic chats
```

Results on this branch:
- **First-experience fixes:** `test_engine` 13/13 (adds identity, agent @, user @, Chinese)
  and `test_browser` 8/8 (adds the new-chat URL change: followed when verified; refused for
  another chat, an unverified text, a URL held by another agent, a non-new start URL). The E2E
  run uses a ChatGPT-like page at `/` that changes to `/c/<id>` after the first message, and
  an @ question from agent A in round 1. Results: URL followed, a directed round 2 for Muse
  only, the identity header visible in the chat text, both discussions completed. Screenshots
  are in `tests/evidence/console-*.png` (zh and en).
- **`test_engine` 9/9 (first version):** 2 and 3 agents (two chats of the same platform), all three modes, review
  isolation, convergence, round limit, End & synthesize, continuing after completion, requirements,
  pause/resume/stop, dropping an unresponsive agent, crash → Recover → resume without resending, an
  uncertain send never resent, context limited to the others' latest positions.
- **`test_browser` 6/6.**
- **Unchanged Candidate 8 suites** `test_recovery_gate`, `test_file_log`, `test_advance_native` and
  `test_consumption_race`: pass.
- **E2E** (`tests/evidence/e2e-report.json`, `two-agents.md`; real headless Chrome and real MCP,
  **synthetic** chat pages):
  - three agents bound through the console's tab picker;
  - a 2-agent collaboration and a 3-agent debate completed, the debate after a pause, a resume and a
    requirement added mid-run (which reached the agents);
  - each converged after 2 rounds, final answers with all sections, no duplicate sends;
  - private-tab and sidebar markers absent from the ledger; a POST without the token was refused
    (403); disconnect worked.

## Not yet verified

- **Real sites:** no run on the real ChatGPT, Muse, Claude or Gemini pages, and no run on
  Windows with your daily Chrome. This sandbox has neither. Whether the selectors, the
  insert-then-Enter submit and the reply detection work on today's pages has to be checked in
  one supervised real run. Fixes would go into `platforms.py` only.
- **Chrome consent:** how often Chrome asks for consent after a reconnect is not measured.
- **Muse preflight:** Candidate 8's composer-readiness preflight for Muse was replaced by the
  composer check in the insert script.
- **Mode D:** project execution with commander, developer, reviewer and acceptance roles is not
  implemented (P1/P2).
