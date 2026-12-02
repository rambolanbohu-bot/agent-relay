"""Bridge executor submissions to the RC14 Human Approval Gate (read-only reuse).

Uses ApprovalStore.check_execution unchanged: it re-verifies, at execution
time, that the decision was approved through the local approval page, that
operation id and params digest match, and that the approval was not used
before. The executor spec hash is part of the digest, so a changed spec
needs a new approval. Nothing here can create or approve a decision.

Not yet wired into orchestrator/run.py: its EXECUTION_WHITELIST is
unchanged (see README, "Core change required").
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "approvals"))
from approvals import _canonical, _sha256  # noqa: E402  (same digest as run.py)

ACTION = "executor_task"


def operation_params(spec, executor_name, trigger):
    """The exact parameters an approver is shown and approves."""
    return {"action": ACTION, "executor": executor_name, "repo": spec.repo,
            "task_id": spec.task_id, "spec_sha256": spec.spec_sha256,
            "trigger": trigger}


def params_digest(params):
    return _sha256(_canonical(params))


def make_authorizer(store, decision_id, operation_id, executor_name, trigger):
    """Return authorizer(spec) -> bool. Consumes the approval when allowed."""
    def authorize(spec):
        digest = params_digest(operation_params(spec, executor_name, trigger))
        allowed, _reason = store.check_execution(decision_id, operation_id, digest)
        return bool(allowed)
    return authorize
