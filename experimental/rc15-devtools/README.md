# RC15 experimental DevTools diagnostics

Base: main at 860801d3da6c72ecd42fba56509a3684cd4b2990 (RC14 v6 release notes).
This branch is NOT a release or a change to the existing relay transport.

## Phase 1: isolated smoke probe

The Python stdlib-only probe negotiates MCP over stdio, discovers the two
read-only tools and calls list_pages and list_extensions. Reports contain only
fixed status/check identifiers; no raw browser responses, URLs, cookies,
screenshots or messages. No automatic dependency installation, existing
profile attachment, extension installation, clicks, sends, or retry.
Only run a trusted explicitly installed and version-pinned upstream package.
The operator supplies the absolute Node executable and MCP JS entry path.
Use a disposable OS test account/profile, not a personal or customer session.
No guarantee that headless extension behavior matches headed Windows Chrome.

```powershell
python -m unittest discover -s experimental/rc15-devtools -p "test_*.py"
python experimental/rc15-devtools/devtools_probe.py --node "C:\path\to\node.exe" --entry "C:\path\to\chrome-devtools-mcp\build\src\index.js"
```

Entry path is illustrative; resolve the installed package's actual bin entry.
(Measured for chrome-devtools-mcp 1.15.0: `out/Default/gen/src/bin/chrome-devtools-mcp.js`;
`build/src/index.js` does not exist in that package.)
A pass means transport/tool availability only, not extension readiness,
receipt verification, or successful message relay. Real Chrome validation pending.

## Gates after Phase 1

1. Recover complete RC14 source/test inventory; reproduce 232/232 tests.
2. Pin dependency version and checksum; verify real isolated Chrome MCP startup,
   cleanup, and extension category (headed Chrome if required).
3. Install only a known unpacked test extension in an isolated profile after
   review; detect missing or wrong extension and service worker independently.
4. Compare diagnostics with native host receipts; observe only, never authorize
   resend or completion using DOM/network evidence alone. Preserve nonce fences,
   uncertain-delivery stop and approval requirements.
5. Test content_script_not_ready, tab restart, worker suspension, stale page
   binding, timeout and wrong destination; ensure no duplicate sends.
6. Keep developer tooling out of CWS and portable runtime distribution.
7. Gemini adapter and assisted repair only after real regression acceptance.

Upstream: https://github.com/ChromeDevTools/chrome-devtools-mcp
Configuration: https://github.com/ChromeDevTools/chrome-devtools-mcp/blob/main/docs/configuration.md
Tool reference: https://github.com/ChromeDevTools/chrome-devtools-mcp/blob/main/docs/tool-reference.md

## Phase 2 additions (Kiro work branch)

Read-only diagnostics on top of the unchanged upstream server. See
`../RC15-STATUS.md` for evidence levels (S simulated, C cloud Linux headless
real Chrome, W Windows real: none yet) and `../WINDOWS-ACCEPTANCE-TASKS.md`.

- `devtools_session.py`: lifecycle, bounded reconnect, circuit breaker, isolation
  flag guard, observe-only tool allowlist, fixed-script `evaluate_script`.
- `devtools_diagnostics.py`: extension, service worker, native-host signal,
  console/network summaries, DOM state. Counts and fixed identifiers only.
- `devtools_redact.py`, `devtools_evidence.py`: leak scanner and evidence writer.
  Evidence is `authority: "none"`: it can never authorise a resend or completion.
- `devtools_diagnose.py`: operator CLI (exit 0 ok, 2 MCP unavailable, 3 evidence refused).
- `devtools_browser.py` (W9 option A): controlled test browser whose lifetime is independent of
  MCP; lease + OS identity checks; `DevToolsSession(browser_profile=...)` is the connect mode.
  Design, threat model and evidence: `W9-ISOLATION.md`. Real tests: `test_real_browser_lifecycle.py`
  (same `RC15_REAL_*` variables; `RC15_REAL_EXT` optional), full procedure: `../windows-handoff/w9_cloud_rehearsal.py`.

```
python experimental/run_rc15_tests.py                 # simulated suites
# opt-in real run (cloud Linux headless Chrome, NOT Windows):
RC15_REAL_NODE=... RC15_REAL_ENTRY=... RC15_REAL_CHROME=... RC15_REAL_EXT=... \
  python -m unittest test_real_cloud_chrome            # run inside this directory
```

`RC15_REAL_EXT` must be a copy of `transport/extension/` under the OS temp
directory, because upstream restricts file access there. In a container, `HOME`
must be writable and Chrome needs `--chromeArg=--no-sandbox`.

## Phase 3 additions

- `check_dom` now reports `selector_fallback_groups` (page drift early warning),
  `composer_kind`, `ambiguous_composer`, `page_hidden`, `page_focused`.
- `observe_reply_stability`, `watch_service_worker`, `soak` (bounded, degrades to a stop).
- Dedicated test profile for signed-in TEST accounts: `devtools_profile.py <dir>` then
  `devtools_diagnose.py --dedicated-profile <dir> [--headed]`. Real browser profile
  locations and unmarked directories are refused. Raw `--userDataDir`,
  `--chromeArg=--user-data-dir/--remote-debugging-*` etc. stay refused.
- Windows execution: `../windows-handoff/TASKBOOK.md`.
