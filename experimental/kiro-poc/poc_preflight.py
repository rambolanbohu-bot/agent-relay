"""Read-only check that a repository is a safe PoC target BEFORE any task is submitted.

    python poc_preflight.py <owner>/<repo>

Uses only GET requests through the executor's allowlisted GitHub client. It never
creates, labels, comments or triggers anything. Exit 0 only when every check passes.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "executors"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "orchestrator"))
from executor_base import ExecutorError, REPO_RE  # noqa: E402
from kiro_github import GitHubApi  # noqa: E402
from policy import PROTECTED_REPOS  # noqa: E402


def preflight(repo, api=None):
    api = api or GitHubApi()
    checks = {}
    if not REPO_RE.match(repo or ""):
        return {"ok": False, "checks": {"repo_name_valid": False}}
    checks["not_the_protected_repository"] = repo not in PROTECTED_REPOS
    checks["name_marks_it_as_disposable"] = "poc" in repo.split("/")[1].lower()
    try:
        info = api.request("GET", "repos/%s" % repo)
    except ExecutorError as error:
        checks["repository_readable"] = False
        return {"ok": False, "checks": checks, "reason": error.reason}
    checks["repository_readable"] = True
    checks["private"] = info.get("private") is True
    checks["not_a_fork"] = not info.get("fork")
    checks["not_archived"] = not info.get("archived")
    checks["issues_enabled"] = info.get("has_issues", True) is True
    checks["we_can_push_and_write_issues"] = bool((info.get("permissions") or {}).get("push"))
    default = info.get("default_branch")
    if isinstance(default, str) and default:
        try:
            checks["default_branch_protected"] = bool(
                api.request("GET", "repos/%s/branches/%s" % (repo, default)).get("protected"))
        except ExecutorError:
            checks["default_branch_protected"] = False
    else:
        checks["default_branch_protected"] = False
    try:
        issues = api.request("GET", "repos/%s/issues?state=all&per_page=100" % repo)
        checks["no_existing_issues_or_prs"] = isinstance(issues, list) and not issues
    except ExecutorError:
        checks["no_existing_issues_or_prs"] = False
    return {"ok": all(checks.values()), "checks": checks}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__)
        return 2
    result = preflight(argv[0])
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
