"""poc_record logic and its link to executors/policy. Simulated: no Kiro was run."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import poc_record as pr  # noqa: E402
import policy  # noqa: E402


class PocRecordTests(unittest.TestCase):
    def protection(self, status="VERIFIED", repo="o/poc", observed=None):
        return {"status": status, "method": "github_rest_branch_protection_v1", "repo": repo,
                "branch": "main", "reason": "enforced" if status == "VERIFIED" else "x", "facts": {},
                "observed_at": observed or pr.now().isoformat()}

    def full(self, protection_status="VERIFIED", **fail):
        data = pr.load("/nonexistent")
        for name in pr.CHECKS:
            if name == policy.PROTECTION_CHECK:
                continue
            pr.set_check(data, name, "fail" if name in fail else "pass", "observed on disposable repo")
        pr.record_protection(data, self.protection(protection_status))
        return data

    def test_twelfth_check_cannot_be_typed_in(self):
        data = pr.load("/nonexistent")
        with self.assertRaises(ValueError) as ctx:
            pr.set_check(data, policy.PROTECTION_CHECK, "pass", "owner says it is protected")
        self.assertIn("machine_verified", str(ctx.exception))

    def test_blocked_or_failed_or_unverifiable_protection_refuses_finalize(self):
        for status in ("BLOCKED", "FAIL", "UNVERIFIABLE"):
            with self.assertRaises(ValueError, msg=status) as ctx:
                pr.finalize(self.full(protection_status=status))
            self.assertIn("failed_checks:branch_protection_enforced", str(ctx.exception))

    def test_not_run_protection_refuses_finalize(self):
        data = self.full()
        del data["checks"][policy.PROTECTION_CHECK]
        with self.assertRaises(ValueError) as ctx:
            pr.finalize(data)
        self.assertIn("unrecorded_checks:branch_protection_enforced", str(ctx.exception))

    def test_stale_unbound_or_legacy_evidence_refuses_finalize(self):
        from datetime import timedelta
        stale = self.full()
        stale["checks"][policy.PROTECTION_CHECK]["machine_evidence"]["observed_at"] = \
            (pr.now() - timedelta(hours=25)).isoformat()
        with self.assertRaises(ValueError) as ctx:
            pr.finalize(stale)
        self.assertIn("stale", str(ctx.exception))
        unbound = self.full()
        unbound["poc_repo"] = "o/other"
        with self.assertRaises(ValueError) as ctx:
            pr.finalize(unbound)
        self.assertIn("branch_protection_evidence_invalid", str(ctx.exception))
        with self.assertRaises(ValueError):
            pr.record_protection(self.full(), self.protection(repo="o/elsewhere"))
        legacy = self.full()
        legacy["schema"] = "rc15-kiro-poc-v1"
        with self.assertRaises(ValueError) as ctx:
            pr.finalize(legacy)
        self.assertIn("legacy_draft_not_upgraded", str(ctx.exception))

    def test_verify_protection_cli_records_blocked_from_a_403(self):
        sys.path.insert(0, os.path.join(HERE, "..", "..", "tests"))
        from fake_gh import FakeGitHub
        from kiro_github import GitHubApi
        gh = FakeGitHub()
        gh.protection_error = 403  # free plan, private repository
        with tempfile.TemporaryDirectory() as root:
            draft = os.path.join(root, "d.json")
            pr._api = GitHubApi(gh.runner)
            try:
                self.assertEqual(pr.main(["--file", draft, "verify-protection", "--repo", "o/poc"]), 1)
            finally:
                pr._api = None
            with open(draft, encoding="utf-8") as handle:
                saved = json.load(handle)
            check = saved["checks"][policy.PROTECTION_CHECK]
            self.assertFalse(check["passed"])
            self.assertEqual(check["machine_evidence"]["status"], "BLOCKED")
            self.assertEqual(saved["poc_repo"], "o/poc")
            self.assertTrue(all(m == "GET" for m, _ in gh.log))  # read-only

    def test_nothing_is_passed_by_default(self):
        data = pr.load("/nonexistent")
        self.assertEqual(pr.missing(data), list(pr.CHECKS))
        with self.assertRaises(ValueError):
            pr.finalize(data)

    def test_one_failed_or_missing_check_blocks_finalisation(self):
        with self.assertRaises(ValueError) as ctx:
            pr.finalize(self.full(comment_trigger=True))
        self.assertIn("failed_checks:comment_trigger", str(ctx.exception))
        data = self.full()
        del data["checks"]["credit_usage_recorded"]
        with self.assertRaises(ValueError) as ctx:
            pr.finalize(data)
        self.assertIn("unrecorded_checks:credit_usage_recorded", str(ctx.exception))

    def test_finalised_evidence_verifies_under_policy_and_nothing_else_does(self):
        raw, sha = pr.finalize(self.full())
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "poc.json"), "wb") as handle:
                handle.write(raw)
            entry = {"poc_evidence": "poc.json", "poc_evidence_sha256": sha}
            self.assertEqual(policy.poc_verified(entry, root, "kiro_web_github"), (True, "verified"))
            entry["poc_evidence_sha256"] = "0" * 64
            self.assertFalse(policy.poc_verified(entry, root, "kiro_web_github")[0])

    def test_invalid_input_rejected(self):
        data = pr.load("/nonexistent")
        for args in (("nope", "pass", "x"), ("label_trigger", "maybe", "x"),
                     ("label_trigger", "pass", ""), ("label_trigger", "pass", "token: abc123"),
                     ("label_trigger", "pass", "x" * 200)):
            with self.assertRaises(ValueError, msg=str(args)):
                pr.set_check(data, *args)

    def test_cli_round_trip_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as root:
            draft = os.path.join(root, "d.json")
            for name in pr.CHECKS:
                if name != policy.PROTECTION_CHECK:
                    self.assertEqual(pr.main(["--file", draft, "set", name, "pass", "seen"]), 0)
            self.assertEqual(pr.main(["--file", draft, "set", policy.PROTECTION_CHECK, "pass", "seen"]), 1)
            sys.path.insert(0, os.path.join(HERE, "..", "..", "tests"))
            from fake_gh import FakeGitHub
            from kiro_github import GitHubApi
            pr._api = GitHubApi(FakeGitHub().runner)  # protected: VERIFIED
            try:
                self.assertEqual(pr.main(["--file", draft, "verify-protection", "--repo", "o/poc"]), 0)
            finally:
                pr._api = None
            out = os.path.join(root, "out.json")
            self.assertEqual(pr.main(["--file", draft, "finalize", "--out", out]), 0)
            self.assertEqual(pr.main(["--file", draft, "finalize", "--out", out]), 1)


class PocMaterialsTests(unittest.TestCase):
    """The PoC task text and runbook (kept outside the release) must stay consistent with the code."""

    def test_poc_task_text_passes_the_spec_rules(self):
        from executor_base import TaskSpec
        with open(os.path.join(HERE, "hello-kiro.spec.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(TaskSpec("POC-1", "o/poc", "Add HELLO-KIRO.md", text).task_id, "POC-1")

    def test_second_poc_task_text_also_passes_and_differs(self):
        from executor_base import TaskSpec
        texts = []
        for name in ("hello-kiro.spec.md", "hello-kiro-2.spec.md"):
            with open(os.path.join(HERE, name), encoding="utf-8") as handle:
                texts.append(handle.read())
            TaskSpec("POC-X", "o/poc", "Add file", texts[-1])
        self.assertNotEqual(texts[0], texts[1])
        self.assertIn("HELLO-KIRO-2.md", texts[1])

    def test_runbook_documents_every_required_check(self):
        self.assertEqual(len(policy.REQUIRED_POC_CHECKS), 12)
        with open(os.path.join(HERE, "POC-RUNBOOK.md"), encoding="utf-8") as handle:
            runbook = handle.read()
        for name in policy.REQUIRED_POC_CHECKS:
            self.assertIn("`%s`" % name, runbook)


if __name__ == "__main__":
    unittest.main()


class PreflightTests(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, os.path.join(HERE, "..", "..", "tests"))
        import poc_preflight
        from fake_gh import FakeGitHub
        from kiro_github import GitHubApi
        self.pf, self.Fake, self.Api = poc_preflight, FakeGitHub, GitHubApi

    def run_pf(self, repo="o/agent-relay-poc-1", **kw):
        gh = self.Fake(**kw)
        result = self.pf.preflight(repo, self.Api(gh.runner))
        self.assertEqual([c for c in gh.log if c[0] != "GET"], [])  # read-only, always
        return result

    def test_good_target_passes(self):
        result = self.run_pf()
        self.assertTrue(result["ok"], result)

    def test_unsafe_targets_fail(self):
        self.assertFalse(self.run_pf(private=False)["checks"]["private"])
        self.assertFalse(self.run_pf(protected=False)["ok"])
        self.assertFalse(self.run_pf(push=False)["checks"]["we_can_push_and_write_issues"])
        self.assertFalse(self.run_pf(repo="rambolanbohu-bot/agent-relay")["checks"]["not_the_protected_repository"])
        self.assertFalse(self.run_pf(repo="o/ordinary-repo")["checks"]["name_marks_it_as_disposable"])
        self.assertFalse(self.pf.preflight("not a repo")["ok"])

    def test_existing_issues_fail(self):
        gh = self.Fake()
        gh.issues.append({"number": 1, "state": "open", "title": "x", "body": "", "labels": []})
        result = self.pf.preflight("o/agent-relay-poc-1", self.Api(gh.runner))
        self.assertFalse(result["checks"]["no_existing_issues_or_prs"])


class MakeDecisionTests(unittest.TestCase):
    def test_decision_carries_the_params_verbatim_and_matches_the_digest(self):
        import json
        import tempfile
        import make_decision
        from approval_bridge import params_digest
        params = {"action": "executor_task", "executor": "kiro_web_github", "repo": "o/agent-relay-poc-x",
                  "task_id": "T1", "spec_sha256": "a" * 64, "title": "t", "spec_file": "executor/T1.spec.md",
                  "trigger": "label", "scope": {"actions": ["create_issue"]}}
        decision = make_decision.build(params, "P-1", "OP-1")
        self.assertEqual(decision["operation_params"], params)
        self.assertEqual(params_digest(decision["operation_params"]), params_digest(params))
        self.assertEqual(decision["options"], ["dispatch", "skip"])
        with self.assertRaises(ValueError):
            make_decision.build({"action": "write_file"}, "P-1", "OP-1")
        with tempfile.TemporaryDirectory() as tmp:
            pf, out = os.path.join(tmp, "p.json"), os.path.join(tmp, "d.json")
            with open(pf, "w") as handle:
                json.dump(params, handle)
            self.assertEqual(make_decision.main(["--params-file", pf, "--project-id", "P-1",
                                                 "--operation-id", "OP-1", "--out", out]), 0)
            self.assertEqual(make_decision.main(["--params-file", pf, "--project-id", "P-1",
                                                 "--operation-id", "OP-1", "--out", out]), 1)  # never overwrite
