# Agent Relay 2.0.0 — dependencies and licenses

Agent Relay itself: MIT License, Copyright (c) 2026 Agent Relay contributors (`LICENSE`).

## Required on the computer (not included)

| Component | Version | Why |
|---|---|---|
| Python | 3.11 or newer | Runs the console (standard library only) |
| Node.js | 20.19 or newer | Runs the Chrome DevTools MCP server |
| Google Chrome | 144 or newer | The browser in which ChatGPT and Muse are signed in |

Optional: `pip install pillow pillow-heif` enables HEIC/HEIF → JPEG conversion of
attachments. Without them, HEIC/HEIF files are rejected with a message.

## Included third-party components

| Component | Version | License | Location in the ZIP | License file |
|---|---|---|---|---|
| chrome-devtools-mcp (Google) | 1.15.0 | Apache-2.0 | `relay_app/node_modules/chrome-devtools-mcp/` | `licenses/chrome-devtools-mcp-LICENSE.txt`; notices of its bundled code in `relay_app/node_modules/chrome-devtools-mcp/out/Default/gen/src/third_party/THIRD_PARTY_NOTICES` |
| Pico CSS | 2.1.1 | MIT | `relay_app/static/vendor/pico.min.css` | `licenses/pico-LICENSE.md` |
| marked | 15.0.12 | MIT | `relay_app/static/vendor/marked.min.js` | `licenses/marked-LICENSE.md` |
| DOMPurify | 3.5.1 | Apache-2.0 or MPL-2.0 | `relay_app/static/vendor/purify.min.js` | `licenses/dompurify-LICENSE.txt` |

chrome-devtools-mcp is pinned by `relay_app/package.json` and `relay_app/package-lock.json`;
it has no further npm dependencies (its own dependencies are bundled inside the package and
listed in its notices file). The console starts it with usage statistics and CrUX lookups turned
off (`--no-usage-statistics --no-performance-crux`).

No other Python or npm packages are used at run time.
