"""Executor enablement policy (RC15). Everything is OFF unless configured.

Config file: <state dir>/executors.json (never committed; state/ is ignored).
    {"enabled": false,
     "executors": {"kiro_web_github": {
         "enabled": false, "poc_repos": [], "allowed_repos": [],
         "poc_evidence": "docs/poc/kiro-web-poc.json",
         "poc_evidence_sha256": "", "credit_budget": null,
         "max_open_per_repo": 1, "allow_public_repo": false,
         "trigger": "label"}}}

Live use of an executor that has not passed a real PoC is restricted to
``poc_repos`` (disposable private repositories) and never to a protected
repository. Verified status is honoured only when the evidence file exists,
matches its recorded SHA-256 and every required check passed.
"""
import hashlib
import json
import os

from executor_base import REPO_RE

PROTECTED_REPOS = ("rambolanbohu-bot/agent-relay",)
REQUIRED_POC_CHECKS = (
    "manual_label_trigger", "label_trigger", "comment_trigger", "task_start_detected", "branch_pr_link",
    "status_retrieval", "result_collection", "failure_timeout_handling",
    "duplicate_and_recursion_guard", "approval_revocation", "credit_usage_recorded",
    # 12th (candidate 2): machine-verified by protection.verify_branch_protection, never typed in.
    "branch_protection_enforced")
POC_SCHEMA = "rc15-kiro-poc-v2"
LEGACY_POC_SCHEMAS = ("rc15-kiro-poc-v1",)  # 11-check evidence: never upgraded automatically
PROTECTION_CHECK = "branch_protection_enforced"


def protection_evidence_ok(check, repo_class_repo):
    """The 12th check must carry machine evidence: VERIFIED, by the known method,
    bound to the evidence's own PoC repository and an explicit branch."""
    if not isinstance(check, dict) or check.get("passed") is not True:
        return False
    ev = check.get("machine_evidence")
    return (isinstance(ev, dict) and ev.get("status") == "VERIFIED"
            and ev.get("method") == "github_rest_branch_protection_v1"
            and isinstance(repo_class_repo, str) and ev.get("repo") == repo_class_repo
            and isinstance(ev.get("branch"), str) and bool(ev.get("branch"))
            and isinstance(ev.get("observed_at"), str) and bool(ev.get("observed_at")))


def load_config(path):
    """Missing, unreadable or malformed config means: everything disabled."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {"enabled": False, "executors": {}}
    if not isinstance(data, dict) or data.get("enabled") is not True \
            or not isinstance(data.get("executors"), dict):
        return {"enabled": False, "executors": {}}
    return data


def poc_verified(entry, skill_root, executor_name):
    """(verified, reason). Never trusts a bare boolean."""
    rel = entry.get("poc_evidence")
    want = entry.get("poc_evidence_sha256")
    if not rel or not want:
        return False, "no_poc_evidence"
    path = os.path.normpath(os.path.join(skill_root, rel))
    if os.path.commonpath([os.path.abspath(skill_root), os.path.abspath(path)]) \
            != os.path.abspath(skill_root):
        return False, "evidence_outside_root"
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
    except OSError:
        return False, "evidence_missing"
    if hashlib.sha256(raw).hexdigest() != want:
        return False, "evidence_hash_mismatch"
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        return False, "evidence_unreadable"
    if data.get("schema") in LEGACY_POC_SCHEMAS:
        return False, "legacy_evidence_not_upgraded"
    if data.get("schema") != POC_SCHEMA or data.get("executor") != executor_name \
            or data.get("environment") != "live_kiro_web" \
            or data.get("repo_class") != "disposable_private":
        return False, "evidence_scope_mismatch"
    checks = data.get("checks") or {}
    for name in REQUIRED_POC_CHECKS:
        if (checks.get(name) or {}).get("passed") is not True:
            return False, "poc_check_not_passed:" + name
    if not protection_evidence_ok(checks.get(PROTECTION_CHECK), data.get("poc_repo")):
        return False, "branch_protection_evidence_invalid"
    return True, "verified"


def check_submit(config, executor_name, repo, descriptor, skill_root):
    """(allowed, reason, entry). Pure policy; reads only the evidence file."""
    if config.get("enabled") is not True:
        return False, "executors_disabled", {}
    entry = config["executors"].get(executor_name)
    if not isinstance(entry, dict) or entry.get("enabled") is not True:
        return False, "executor_disabled", {}
    if descriptor is None or not descriptor.implemented:
        return False, "executor_not_implemented", entry
    if not isinstance(repo, str) or not REPO_RE.match(repo):
        return False, "bad_repo", entry
    verified, why = poc_verified(entry, skill_root, executor_name)
    if verified:
        if repo not in (entry.get("allowed_repos") or []):
            return False, "repo_not_allowed", entry
        return True, "verified_executor", entry
    if repo in PROTECTED_REPOS:
        return False, "protected_repo_requires_verified_poc", entry
    if repo not in (entry.get("poc_repos") or []):
        return False, "unverified_executor_poc_repos_only", entry
    return True, "poc_repo_only", entry
