# Agent Relay — Open Source First: assessment and Chrome DevTools MCP transport PoC

- **Branch:** `poc/oss-first-mcp-transport`, from `058cfdf`. All changes are under `experimental/oss-first/`.
- **Candidate 8:** frozen. Its ZIP, build commit `d792db5` and branch are untouched; no Candidate 9.
- **Production Release:** HOLD.

**Result in one line:** the official `chrome-devtools-mcp` 1.15.0 can carry the whole relay. The Candidate 8 orchestrator, Adapter, ledger, recovery gate and locks run on top of it **unchanged**. A 3-round ChatGPT ↔ Muse relay passed in a real Chrome with real MCP against **synthetic** chats. A run with the user's real daily Chrome, ChatGPT and Muse was **not possible from this sandbox** (see 6.2).

## 1. Open-source assessment

Versions, licenses and dates come from the npm and PyPI registries, queried 2026-12-05.

| Project | Version | License | Latest release | Direct deps | Fit for Agent Relay |
|---|---|---|---|---|---|
| **ChromeDevTools/chrome-devtools-mcp** | 1.15.0 (pinned) | Apache-2.0 | 2026-12-02 | 0 (bundled) | **Chosen transport.** Official Chrome team project. Exposes `list_pages`, `evaluate_script`, `type_text` with explicit `pageId` (no tab activation). `--autoConnect` attaches to the user's running Chrome 144+ after the user enables remote debugging in `chrome://inspect/#remote-debugging`; Chrome then asks the user to allow each connection ([Chrome for Developers](https://developer.chrome.com/blog/chrome-devtools-mcp-debug-your-browser-session), [auto-connect guide](https://developer.chrome.com/docs/devtools/agents/use-cases/auto-connect)). Node ≥ 20.19 on Windows. Already used by RC15 diagnostics |
| Puppeteer | 26.0.0 | Apache-2.0 | 2026-12-02 | 6 | The library inside chrome-devtools-mcp. Using it directly would mean writing what MCP already ships (page targeting, input, lifecycle). Fallback only if MCP lacks a needed capability |
| Playwright | 1.65.x | Apache-2.0 | 2026-12-05 / -01 | 1 | Excellent for launched browsers; attaching to the daily Chrome needs a debugging port (`connectOverCDP`), the same consent question with less Chrome-specific integration. Not needed |
| Browser Use | 1.0.9 | MIT | 2026-11-26 | 10 | LLM-driven agent: needs a model API key and decides actions itself. Not deterministic; it would act on page content that we do not control. **Rejected** for a transport that must never click the wrong thing |
| Stagehand | 4.5.0 | MIT | 2026-12-04 | 4 | Same class (LLM-assisted actions, Browserbase-oriented). **Rejected** for the same reason |
| Microsoft AutoGen | 0.7.5 | MIT | 2025-09-30 | 1 | In maintenance mode since October 2025; Microsoft Agent Framework is its successor ([microsoft/autogen](https://github.com/Microsoft/AutoGen)). Its multi-agent chat runs LLM agents through APIs, while Agent Relay relays between two web chats the user already uses. **Not adopted** |
| LangGraph | 1.2.25 (py) / 1.7.7 (js) | MIT | 2026-12-01 / -03 | 6 / 4 | Durable, checkpointed graphs. Our flow is a linear two-party relay whose safety lives in an append-only ledger with dedup, recovery and per-project locks. LangGraph would add a second state store without replacing those guarantees. **Not now**; worth revisiting only for branching workflows |

## 2. Current code mapped to open-source capabilities

Non-blank lines; counts with `grep -cv '^\s*$'`.

| Module (Candidate 8) | Lines | Decision | Reason |
|---|---|---|---|
| `transport/extension/` (background, content, popup, manifest) | 3,265 | **REMOVE** (in the MCP mode) | Tab targeting, input, reading and readiness are what chrome-devtools-mcp ships. Kept only until the MCP mode passes real-machine acceptance |
| `transport/native_host.py` + `agent-relay-host.c` + exe (224 KB) | 661 + 227 | **REMOVE** (in the MCP mode) | The MCP server is the bridge process; no Native Messaging registration, no exe |
| Service worker lifecycle, reconnect breaker (`background.js`) | (in the above) | **REMOVE / REUSE** | MCP reconnects and Chrome owns the session; our bounded restart stays in the transport wrapper |
| Extension popup authorization | (in the above) | **ADAPT** | Replaced by two explicit user actions: enabling remote debugging and allowing the Chrome prompt, plus an exact-URL allowlist of two test chats (`chats.json`). See the security trade-off in 5 |
| `transport/adapter.py` send transaction, reply binding, one consumption, recovery checks | 886 | **KEEP** (unchanged) | No open-source tool provides an exactly-once, crash-safe send/read ledger. Only the Native Host I/O hooks are replaced |
| `orchestrator/run.py`, `file_log.py`, `locking.py` | 2,413 | **KEEP** (unchanged) | Ledger, dedup, round cap, project lock, project-wide recovery gate, `recover`: audited, reviewed and specific to the product's safety rules |
| `approvals/`, `executors/` | 1,216 / 1,296 | **KEEP** | Unrelated to the browser transport |
| `experimental/rc15-devtools` (MCP client, page parser, diagnostics, lifecycle) | 1,890 | **REUSE** parts / **REMOVE** rest | The PoC reuses `StdioClient`, `negotiate`, `discover_tools` and `parse_pages`. Controlled-browser lifecycle and W9 isolation tooling are no longer needed when MCP is the transport |
| `windows_e2e_test/`, `install.py`/`uninstall.py` (registry), BAT files | 1,455 / 484 / 114 | **REMOVE** (most) | Their job is registering and testing the Native Host and the extension |
| Extension / host / authorization tests | 10,374 | **REMOVE** with the components | Replaced by transport tests (4 now) plus the unchanged gate and ledger tests |
| `experimental/oss-first/mcp_transport.py`, `page_scripts.py` | 156 + 63 | **BUILD** (new, small) | Gap that no tool covers: the extension-compatible envelope adapter, exact-URL scoping, a three-tool allowlist, and reply binding by our own sent text |
| Site selectors (`content.js` knowledge) | — | **KEEP** | Reused unchanged in `page_scripts.py`; still unverified on today's real pages |

## 3. Recommended minimal architecture

```
user's daily Chrome (logged in; remote debugging enabled by the user; each connection allowed in Chrome)
   │  Chrome DevTools Protocol (local)
chrome-devtools-mcp 1.15.0  (official, pinned; Node)
   │  MCP stdio, 3 tools: list_pages / evaluate_script (fixed scripts) / type_text
McpTransport  (experimental/oss-first, 219 lines)  ── exact chat URL allowlist
   │  same envelopes as the extension (send_result / read_result / health_result)
Adapter + run.py + file_log  (Candidate 8, unchanged: ledger, exactly-once, recovery gate, locks)
   │
relay driver (relay.py) ── ChatGPT ↔ Muse rounds
```

Removed from the install: the Chrome extension (load unpacked), the Native Messaging registry entries, the host exe, and the service worker. Added: Node.js plus the pinned MCP package.

## 4. Runnable PoC

| File | Role |
|---|---|
| `mcp_transport.py` | Adapter hooks over MCP (`write` / `wait`) |
| `page_scripts.py` | Fixed read and focus scripts; selectors from `content.js` |
| `relay.py` | Relay driver on the unchanged `Runner`: seed → ChatGPT, then each round ChatGPT reply → Muse, Muse reply → ChatGPT |
| `synthetic_sites.py` | Local ChatGPT-like and Muse-like chats with streaming replies, plus a private chat and sidebar that must never be read |
| `poc_synthetic.py` | End-to-end run (real Chrome, real MCP) plus robustness scenarios |
| `test_mcp_transport.py` | Transport scope tests with a fake MCP client |

Real use, once on Windows:

```powershell
# Chrome 144+: chrome://inspect/#remote-debugging -> enable; create two NEW non-sensitive test chats
'{"chatgpt": "https://chatgpt.com/c/<id>", "muse": "https://muse.ai/<path>"}' | Set-Content chats.json
py -3 experimental\oss-first\relay.py --skill-root <Candidate 8 install> --chats chats.json --connect autoConnect `
      --entry <node_modules>\chrome-devtools-mcp\out\Default\gen\src\bin\chrome-devtools-mcp.js --rounds 3 --evidence relay.json
# click "Allow" in Chrome's remote-debugging dialog
```

## 5. Comparison

| | Candidate 8 (extension + Native Host) | MCP transport |
|---|---|---|
| Transport code we own | ~4,150 lines (extension 3,265, host 888) + exe + installer/registry ~600 + E2E tools ~1,450 | **219 lines** (+129 driver) |
| Transport-specific tests we own | ~10,400 lines | 4 tests so far (+ the unchanged gate and ledger suites) |
| Runtime dependencies | Python; a compiled exe; an unpacked extension | Python; Node ≥ 20.19; `chrome-devtools-mcp` (0 direct deps, Apache-2.0) |
| Install steps | Unzip, `install.py` (registry), load the unpacked extension (Developer mode), authorize each chat in the popup | Install Node and the pinned package, enable remote debugging once, allow the connection prompt, write `chats.json` |
| Maintenance | Our selectors, plus extension, service-worker and Native Messaging lifecycle bugs (most RC14–RC15 defects were here) | Our selectors only; lifecycle and CDP plumbing maintained by the Chrome team; pin and re-test on each upgrade |
| Stability evidence | Large regression suites; Windows acceptance still incomplete (W1, W3, W4, W11, W14) | 3-round synthetic relay and 4 scenarios; **no real-site or Windows run yet** |
| Security boundary | **Narrow by construction:** the extension has `tabs`, `storage`, `nativeMessaging` and two host permissions, and reads only chats the user authorized in the popup | **Broad by construction:** while remote debugging is on and a connection is allowed, the MCP process can control **every** tab and the whole profile, including logged-in sessions. Our scope limits (exact URLs, 3 tools, fixed scripts) are enforced in our code, not by Chrome. Any local process that obtains a Chrome-approved connection has the same power |

The security row is the main cost of the simplification. The previous acceptance rules for customer mode said "no DevTools debugging port in the everyday browser". `--autoConnect` uses Chrome's own toggle and per-connection consent rather than a command-line port, but it still enables remote debugging of the everyday profile. **This needs an explicit decision from the project owner.**

## 6. Evidence

### 6.1 Run in this sandbox (`evidence/`)

Environment: Chrome for Testing 151.0.7922.10, headless, test profile; the official `chrome-devtools-mcp` 1.15.0 over `--browserUrl` (loopback). The synthetic chats are served as `chatgpt.com.localtest` and `muse.ai.localtest`, so the unchanged Adapter derives the right sender; the Adapter's site-origin table is overridden for these test origins only (`--synthetic-origins`). Files: `evidence/poc-report.json`, `evidence/relay-3-rounds.json`, `evidence/run.log`.

- **Three-round relay:** `rounds_completed: 3`, `status: completed`.
  - 14 effective messages, turns 1–14 consecutive; `file_log verify` ok; no recovery blockers.
  - Sequence: seed → ChatGPT `TASK 1` → Muse `RESULT … TASK 1` → ChatGPT `TASK 2` → … → ChatGPT `TASK 4`.
  - Streaming replies were polled 7 times as `waiting_for_reply` and never recorded partially.
  - MCP calls: 43 `list_pages`, 43 `evaluate_script`, 7 `type_text`; 30.4 s total.
- **Privacy:** none of the markers in the private tab's content, its tab title or the sidebar reached the ledger.
- **Scenarios:**
  - **Reload during a reply:** `waiting_for_reply`, no content returned.
  - **MCP server killed, new server started:** the same project continued; a reply was read after reconnecting; turn 3.
  - **Authorized tab switched to another chat** (URL no longer the allowed one): the send was refused, with 0 new `send_intent` records.
  - **Reply consumed without being recorded:** the next `advance` read and `advance` send both returned `manual_recovery_required`; then `recover` → `recovered` and `resume` → `resumed`. This is the unchanged Candidate 8 gate.
  - `verify` ok. Tools used: `evaluate_script`, `list_pages`, `type_text` only.
- **Transport tests:** 4/4 pass (exact URL, tool allowlist, reply binding to our own text, refusal before typing reported as not sent).

### 6.2 Environment block: no real-site evidence

The sandbox has no access to the user's daily Chrome, no ChatGPT or Muse login, and no Windows desktop. Therefore **steps 1–3 and 8 of the requested MVP (connect to the daily Chrome, reuse logins, locate the real test chats, three real relay rounds) are NOT RUN**. I did not attempt them with other accounts or by bypassing any site protection. What remains unknown until a real run:

- whether `type_text` + Enter submits in today's ChatGPT and Muse composers;
- whether the inherited selectors still match the real pages;
- how the per-connection consent dialog behaves across MCP restarts;
- Cloudflare and other human checks, which must stay with the user.

### 6.3 Findings while building the PoC

- The Candidate 8 sender rule derives the sender from the origin containing `chatgpt.com` / `muse.ai`, so other origins are recorded as `unknown` and then rejected by the recovery validation. This is correct for production; the synthetic run uses `*.localtest` host names to stay honest.
- `run.py` records every sent message as sender `muse` (the Muse session is the orchestrator). In a symmetric ChatGPT ↔ Muse relay, the transcript therefore does not say which site a message was sent to; the ledger's `send_intent.site` does.
- The default round cap (3 rounds = 6 turns) is shorter than a three-hop relay (14 turns). The driver raises `run.MAX_ROUNDS` as configuration; no code was changed.
- A page reload during a reply can lose a synthetic reply. On the real sites, history should reload from the server, but this is unverified.

## 7. Recommendation

**GO for a limited next step; NO-GO for replacing the Candidate 8 transport now.**

- **GO:** one supervised real-machine run of this PoC on Windows. The user's own daily Chrome, two new non-sensitive test chats, the user clicks Allow, and Codex records the result. Measure the four unknowns in 6.2 plus W11-style criteria (6/6 messages, no duplicates, ledger verify).
- **Prerequisite for that run:** the owner accepts the broader security boundary of remote debugging on the everyday profile, or chooses a dedicated Chrome profile for the relay, which keeps logins separate but requires logging in there once.
- **If the real run passes:** make the MCP transport an optional mode beside the extension (not a replacement), then remove the extension, Native Host and their tests only after it passes the Windows acceptance gates. This would remove roughly 4,000 product lines, an exe, the registry installer and ~10,000 test lines.
- **If `type_text` or the selectors fail on the real sites,** fix `page_scripts.py` only. The rest stays unchanged.
- **Do not adopt** Browser Use, Stagehand, AutoGen or LangGraph for this product now (reasons in section 1).
