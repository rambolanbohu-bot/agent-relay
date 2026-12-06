#!/bin/sh
# Agent Relay console: one-click start (macOS / Linux). Needs Python 3.11+ and Node.js 20.19+.
cd "$(dirname "$0")" || exit 1
command -v node >/dev/null || { echo "Node.js 20.19 or newer is required: https://nodejs.org"; exit 1; }
[ -d relay_app/node_modules/chrome-devtools-mcp ] || (cd relay_app && npm ci --no-audit --no-fund) || exit 1
exec python3 -m relay_app "$@"
