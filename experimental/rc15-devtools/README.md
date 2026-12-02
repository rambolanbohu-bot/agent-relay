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
