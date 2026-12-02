# RC15 Executor Adapter (experimental)

Not wired into `orchestrator/run.py`. The relay core never imports this package.
An executor is a development executor, not a chat participant: it takes one
approved task spec and returns a branch/PR. It does not carry ChatGPT/Muse
messages and does not replace the Chrome DevTools MCP diagnostics.

- `executor_base.py`: `TaskSpec`, `Executor` template. Default-deny authorizer.
  Submission reuses the RC14 `file_log` send transaction (intent, success or
  failed, uncertain). An unverifiable outcome is UNCERTAIN and is never resent.
- `kiro_github.py`: Kiro Web through GitHub (`kiro` label or `/kiro` comment), via
  `gh api` REST only. Allowlisted requests: reads, POST issue, POST issue comment.
  No merge, close, branch write or GraphQL can be expressed.
- `approval_bridge.py`: authorizer backed by the real `ApprovalStore.check_execution`.
- `fake_gh.py`: simulated GitHub for tests. NOT real GitHub, NOT real Kiro.

```
python -m unittest discover -s experimental/rc15-executors -p "test_*.py"
```

## Unverified against live Kiro

1. Whether a script-authored `/kiro` comment triggers Kiro (docs describe user comments).
2. How Kiro links its PR to the issue; `_linked_prs` matches `#<issue>` or the
   hidden task marker and is a heuristic.
3. Whether "Needs attention" is visible through GitHub; until known the status
   is `NEEDS_ATTENTION_SUSPECTED` after a configurable silence.
4. Kiro Web has no public task API that I found in the official docs; none is used.

Issues on a public repository are public, so `public_repo_refused` is the default.

## Core change required (not made)

To dispatch from a project, `orchestrator/run.py` needs `EXECUTION_WHITELIST` to
include `executor_task` and an `execute` branch that builds the executor with
`approval_bridge.make_authorizer`. That edits RC14 core files and needs explicit
authorization.
