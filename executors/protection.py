"""Effective default-branch protection, verified live and read-only (RC15 candidate 2, P0-B).

The 12th mandatory Kiro PoC check, and the gate the formal (verified) executor
re-runs at every submission. "Configured" is not enough: the branch must be
reported ``protected`` AND its classic protection must actually require a
reviewed pull request, apply to administrators, and forbid force pushes and
deletion. Statuses:

  VERIFIED      every requirement observed now, bound to repo + default branch
  BLOCKED       GitHub refuses to provide protection (e.g. 403: the plan does not
                offer branch protection for private repositories)
  FAIL          readable, but not protected or a requirement is missing
  UNVERIFIABLE  anything else (network, timeout, unexpected answer). Never a pass.

Rulesets (``rules/branches``) are recorded as a fact only: the REST view cannot
show bypass actors without admin rights, so rulesets alone never verify.
"""
from datetime import datetime, timezone

from executor_base import ExecutorError, REPO_RE

STATUSES = ("VERIFIED", "BLOCKED", "FAIL", "UNVERIFIABLE")
METHOD = "github_rest_branch_protection_v1"


def _enabled(obj):
    return isinstance(obj, dict) and obj.get("enabled") is True


def verify_branch_protection(api, repo, now=None):
    observed = (now or (lambda: datetime.now(timezone.utc).isoformat()))()
    result = {"status": "UNVERIFIABLE", "method": METHOD, "repo": repo, "branch": None,
              "observed_at": observed, "facts": {}, "reason": None}
    if not isinstance(repo, str) or not REPO_RE.match(repo):
        result["reason"] = "bad_repo"
        return result
    try:
        info = api.request("GET", "repos/%s" % repo)
        branch = info.get("default_branch") if isinstance(info, dict) else None
        if not isinstance(branch, str) or not branch:
            result["reason"] = "default_branch_unknown"
            return result
        result["branch"] = branch
        summary = api.request("GET", "repos/%s/branches/%s" % (repo, branch))
        result["facts"]["branch_reports_protected"] = bool(
            isinstance(summary, dict) and summary.get("protected") is True)
        try:
            rules = api.request("GET", "repos/%s/rules/branches/%s" % (repo, branch))
            result["facts"]["ruleset_rule_types"] = sorted(
                {r.get("type") for r in rules if isinstance(r, dict) and isinstance(r.get("type"), str)}
            ) if isinstance(rules, list) else []
        except ExecutorError:
            result["facts"]["ruleset_rule_types"] = None  # not readable: recorded, not trusted
        try:
            prot = api.request("GET", "repos/%s/branches/%s/protection" % (repo, branch))
        except ExecutorError as error:
            if error.reason == "github_http_403":
                result.update(status="BLOCKED", reason="protection_api_forbidden")
            elif error.reason == "github_http_404":
                result.update(status="FAIL", reason="branch_not_protected")
            else:
                result["reason"] = "protection_unreadable:" + error.reason
            return result
    except ExecutorError as error:
        result["reason"] = "unreadable:" + error.reason
        return result
    if not isinstance(prot, dict):
        result["reason"] = "protection_bad_response"
        return result
    reviews = prot.get("required_pull_request_reviews")
    count = reviews.get("required_approving_review_count") if isinstance(reviews, dict) else None
    facts = result["facts"]
    facts.update({
        "pull_request_required": isinstance(reviews, dict),
        "required_approving_reviews": count if isinstance(count, int) else 0,
        "enforce_admins": _enabled(prot.get("enforce_admins")),
        "force_pushes_blocked": isinstance(prot.get("allow_force_pushes"), dict)
                                and prot["allow_force_pushes"].get("enabled") is False,
        "deletions_blocked": isinstance(prot.get("allow_deletions"), dict)
                             and prot["allow_deletions"].get("enabled") is False})
    missing = [k for k, ok in (
        ("branch_reports_protected", facts["branch_reports_protected"]),
        ("pull_request_required", facts["pull_request_required"]),
        ("required_approving_reviews", facts["required_approving_reviews"] >= 1),
        ("enforce_admins", facts["enforce_admins"]),
        ("force_pushes_blocked", facts["force_pushes_blocked"]),
        ("deletions_blocked", facts["deletions_blocked"])) if not ok]
    if missing:
        result.update(status="FAIL", reason="missing:" + ",".join(missing))
    else:
        result.update(status="VERIFIED", reason="enforced")
    return result
