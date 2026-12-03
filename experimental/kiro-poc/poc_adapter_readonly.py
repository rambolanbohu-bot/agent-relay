"""Run the Executor Adapter's READ-ONLY status/collect against a PoC issue (real GitHub).

    python poc_adapter_readonly.py <issue-number> [status|collect]

No ledger is written (no message id is passed) and the adapter's own request allowlist applies.
Output is metadata only and carries untrusted_external_data.
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "executors"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "orchestrator"))
from kiro_github import KiroGitHubExecutor  # noqa: E402

POC_REPO = "rambolanbohu-bot/agent-relay-kiro-poc"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or not argv[0].isdigit():
        print(__doc__)
        return 2
    mode = argv[1] if len(argv) > 1 else "status"
    with tempfile.TemporaryDirectory() as tmp:
        ex = KiroGitHubExecutor(os.path.join(tmp, "unused.jsonl"), stall_after_seconds=900)
        handle = {"repo": POC_REPO, "issue": int(argv[0]), "trigger": "label", "created_ts": None}
        out = ex.collect(handle) if mode == "collect" else ex.status(handle)
    print(json.dumps(out, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
