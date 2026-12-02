# Executors (disabled by default)

Generic Executor Adapter for Agent Relay RC15. An executor is a development
executor, not a chat participant: it takes one approved task spec and returns a
branch/PR. It does not carry ChatGPT/Muse messages and does not replace the
Chrome DevTools MCP diagnostics.

Everything is off unless `orchestrator/state/executors.json` enables it, and a
submission is only possible through `run.py execute` with a local-approval-page
approval bound to executor, repository, task hash, trigger and operation scope.
`run.py` imports this package lazily, so a broken package cannot affect the relay.

| Module | Role |
|---|---|
| `executor_base.py` | `TaskSpec`, `Executor` template, task lifecycle states, per-repo open-task limit, RC14 `file_log` send transaction (UNCERTAIN, never resubmitted) |
| `registry.py` | registry and capability discovery; `codex` and `kiro_cli` are reserved names with no implementation |
| `policy.py` | enablement rules; unverified executors only in disposable `poc_repos`, never the protected repository; PoC evidence must match its SHA-256 and pass all required checks |
| `approval_bridge.py` | authorizer backed by the real `ApprovalStore.check_execution` |
| `kiro_github.py` | Kiro Web through GitHub (`kiro` label or `/kiro` comment) via `gh api` REST only; no merge/close/push/GraphQL |
| `usage.py` | credit accounting (manual observations only) and budget guard |
| `audit.py` | append-only audit log (identifiers and reason codes only) |

Unverified against live Kiro (see `experimental/kiro-poc/POC-RUNBOOK.md`): whether a
script-authored `/kiro` comment triggers Kiro; how Kiro links its PR to the issue
(`_linked_prs` is a heuristic); whether "Needs attention" is visible through GitHub;
how credits are exposed (no API source is known, so usage is manual).
Issues on a public repository are public, so `public_repo_refused` is the default.
