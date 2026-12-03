"""RC15 candidate 2, P0-B fix 2: effective default-branch protection (12th PoC check)
and the live re-check on every formal (verified) submission. Simulated GitHub only."""
import hashlib
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in ("executors", "orchestrator", "approvals"):
    sys.path.insert(0, str(ROOT / _p))
sys.path.insert(0, str(HERE))

import policy  # noqa: E402
import protection  # noqa: E402
from fake_gh import FakeGitHub, full_protection  # noqa: E402
from kiro_github import GitHubApi  # noqa: E402
from test_executor_dispatch import Env  # noqa: E402

REPO = "owner/formal-repo"


def check(gh, repo="o/r"):
    return protection.verify_branch_protection(GitHubApi(gh.runner), repo, now=lambda: "T")


class VerifierTests(unittest.TestCase):
    def test_enforced_protection_verifies_and_is_bound(self):
        gh = FakeGitHub(default="trunk")
        result = check(gh)
        self.assertEqual((result["status"], result["repo"], result["branch"], result["observed_at"]),
                         ("VERIFIED", "o/r", "trunk", "T"))
        self.assertEqual(result["method"], "github_rest_branch_protection_v1")
        self.assertTrue(all(method == "GET" for method, _ in gh.log))
        self.assertIn(("GET", "repos/o/r/branches/trunk/protection"), gh.log)

    def test_free_plan_403_is_blocked(self):
        gh = FakeGitHub()
        gh.protection_error = 403
        self.assertEqual(check(gh)["status"], "BLOCKED")

    def test_unprotected_or_incomplete_protection_fails(self):
        self.assertEqual(check(FakeGitHub(protected=False))["status"], "FAIL")
        for broken in (dict(required_pull_request_reviews=None),
                       dict(required_pull_request_reviews={"required_approving_review_count": 0}),
                       dict(enforce_admins={"enabled": False}),
                       dict(allow_force_pushes={"enabled": True}),
                       dict(allow_deletions={"enabled": True})):
            gh = FakeGitHub()
            gh.protection = full_protection(**broken)
            result = check(gh)
            self.assertEqual(result["status"], "FAIL", broken)
            self.assertTrue(result["reason"].startswith("missing:"))

    def test_configured_but_not_in_force_fails(self):
        gh = FakeGitHub()
        gh.protected = False  # branch summary says unprotected although rules exist
        result = check(gh)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("branch_reports_protected", result["reason"])

    def test_anything_unexpected_is_unverifiable_never_a_pass(self):
        def timeout(args, input_text=None):
            raise subprocess.TimeoutExpired("gh", 1)
        self.assertEqual(protection.verify_branch_protection(GitHubApi(timeout), "o/r")["status"],
                         "UNVERIFIABLE")
        gh = FakeGitHub()
        gh.protection_error = 500
        self.assertEqual(check(gh)["status"], "UNVERIFIABLE")
        self.assertEqual(check(gh, repo="../x")["status"], "UNVERIFIABLE")
        gh = FakeGitHub()
        gh.repo["default_branch"] = None
        self.assertEqual(check(gh)["status"], "UNVERIFIABLE")

    def test_rulesets_alone_never_verify(self):
        gh = FakeGitHub(protected=False)
        gh.rules = [{"type": "pull_request"}, {"type": "non_fast_forward"}, {"type": "deletion"}]
        result = check(gh)
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(result["facts"]["ruleset_rule_types"], ["deletion", "non_fast_forward", "pull_request"])


class LiveCheckOnFormalSubmitTests(Env):
    """A verified PoC is not enough: protection must be in force at submission time."""

    def formal_config(self):
        checks = {name: {"passed": True, "evidence": "recorded"} for name in policy.REQUIRED_POC_CHECKS}
        checks[policy.PROTECTION_CHECK]["machine_evidence"] = {
            "status": "VERIFIED", "method": "github_rest_branch_protection_v1", "repo": "o/poc",
            "branch": "main", "observed_at": "2026-12-03T00:00:00+00:00"}
        raw = json.dumps({"schema": policy.POC_SCHEMA, "executor": "kiro_web_github", "poc_repo": "o/poc",
                          "environment": "live_kiro_web", "repo_class": "disposable_private",
                          "checks": checks}).encode("utf-8")
        Path(self.root, "poc.json").write_bytes(raw)
        self.config(poc_evidence="poc.json", poc_evidence_sha256=hashlib.sha256(raw).hexdigest(),
                    allowed_repos=[REPO])

    def test_formal_submit_refused_without_live_protection_and_approval_survives(self):
        self.formal_config()
        path, params, _ = self.prepare(repo=REPO)
        created = self.decide(params)
        for mode in ("blocked", "unprotected", "timeout"):
            if mode == "blocked":
                self.gh.protection_error = 403
            elif mode == "unprotected":
                self.gh.protection_error, self.gh.protected = 404, False
            else:
                original = self.gh.runner

                def slow(args, input_text=None, _o=original):
                    if args[3].endswith("/protection"):
                        raise subprocess.TimeoutExpired("gh", 1)
                    return _o(args, input_text)
                self.runner.executor_api = GitHubApi(slow)
            code, out = self.execute(created, path)
            self.assertEqual(out["reason"], "branch_protection_not_enforced", mode)
            self.assertEqual(self.executions(), 0, mode)  # approval not consumed
            self.assertEqual(self.issues(), 0, mode)
        self.runner.executor_api = GitHubApi(self.gh.runner)
        self.gh.protection_error, self.gh.protected, self.gh.protection = None, True, full_protection()
        code, out = self.execute(created, path)
        self.assertEqual((code, out["status"]), (0, "submitted"), out)

    def test_poc_repo_path_is_unchanged_and_never_formal(self):
        self.config()  # no evidence: PoC repos only
        self.gh.protection_error = 403
        path, params, _ = self.prepare()
        code, out = self.execute(self.decide(params), path)
        self.assertEqual(out["status"], "submitted")  # disposable PoC repo, unverified path
        self.assertFalse(policy.poc_verified({}, self.root, "kiro_web_github")[0])


if __name__ == "__main__":
    unittest.main()
