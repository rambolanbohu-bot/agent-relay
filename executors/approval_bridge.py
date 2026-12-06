"""Bridge executor submissions to the RC14 Human Approval Gate (read-only reuse).

Uses ApprovalStore.check_execution unchanged: it re-verifies, at execution
time, that the decision was approved through the local approval page, that
operation id and params digest match, and that the approval was not used
before. The executor spec hash is part of the digest, so a changed spec
needs a new approval. Nothing here can create or approve a decision.

Wired into orchestrator/run.py `execute` (action "executor_task"); the
write_file whitelist entry is unchanged.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "approvals"))
from approvals import _canonical, _sha256  # noqa: E402  (same digest as run.py)

ACTION = "executor_task"


def operation_params(spec, executor_name, trigger, scope, title, spec_file):
    """The exact parameters an approver is shown and approves: executor,
    target repository, task content (hash), trigger and operation scope."""
    return {"action": ACTION, "executor": executor_name, "repo": spec.repo,
            "task_id": spec.task_id, "spec_sha256": spec.spec_sha256,
            "title": title, "spec_file": spec_file, "trigger": trigger, "scope": scope}


def params_digest(params):
    return _sha256(_canonical(params))


def make_authorizer(store, decision_id, operation_id, params):
    """Return authorizer(spec) -> bool for the exact approved ``params``.

    The spec handed in by the executor must reproduce ``params`` exactly
    (so the approved hash, repo, executor, trigger, scope and title cannot
    differ from what is submitted). Consumes the approval when allowed.
    """
    def authorize(spec):
        try:
            rebuilt = operation_params(spec, params["executor"], params["trigger"],
                                       params["scope"], params["title"], params["spec_file"])
        except (KeyError, TypeError):
            return False
        if rebuilt != params:
            return False
        allowed, _reason = store.check_execution(decision_id, operation_id, params_digest(params))
        return bool(allowed)
    return authorize


RELEASE_ACTION = "executor_release"


def release_params(spec, executor_name, spec_file, reason):
    """What an approver approves to free the slot of a task that provably never
    reached the remote side. Bound to executor, repo, task, spec hash and reason."""
    return {"action": RELEASE_ACTION, "executor": executor_name, "repo": spec.repo,
            "task_id": spec.task_id, "spec_sha256": spec.spec_sha256,
            "spec_file": spec_file, "reason": reason}


def make_release_authorizer(store, decision_id, operation_id, params):
    """authorizer(spec) for exactly ``params``; consumes the approval when allowed.
    A task-submission approval can never authorise a release (different action and digest)."""
    def authorize(spec):
        try:
            rebuilt = release_params(spec, params["executor"], params["spec_file"], params["reason"])
        except (KeyError, TypeError):
            return False
        if rebuilt != params:
            return False
        allowed, _reason = store.check_execution(decision_id, operation_id, params_digest(params))
        return bool(allowed)
    return authorize
