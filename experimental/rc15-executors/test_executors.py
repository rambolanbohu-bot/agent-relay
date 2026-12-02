"""Executor adapter + Kiro/GitHub backend against a simulated GitHub.

Simulated only. No live Kiro, no live GitHub, no Windows.
"""
import ast
import os
import sys
import tempfile
import unittest
from pathlib import Path

import approval_bridge
from executor_base import ExecutorError, NotAuthorized, TaskSpec
from fake_gh import FakeGitHub
from kiro_github import GitHubApi, KiroGitHubExecutor, MARKER_RE

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "orchestrator"))
import file_log  # noqa: E402


def spec(task_id="T1", text="Add a unit test for X.\nDo not touch other files."):
    return TaskSpec(task_id, "o/r", "Add test for X", text, project_id="P-1")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = os.path.join(self.tmp.name, "exec.jsonl")
        self.gh = FakeGitHub()
        self.now = [1000.0]

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, allow=True, **kw):
        return KiroGitHubExecutor(
            self.ledger, authorizer=(lambda s: allow), api=GitHubApi(self.gh.runner),
            clock=lambda: self.now[0], **kw)

    def kinds(self):
        return [r["kind"] for r in file_log.read_records(self.ledger)]


class SpecTests(unittest.TestCase):
    def test_hash_and_ids(self):
        s = spec()
        self.assertEqual(len(s.spec_sha256), 64)
        self.assertEqual(s.message_id, "exec-T1")
        self.assertNotEqual(spec(text="other").nonce, s.nonce)

    def test_validation(self):
        bad = [("../x", "o/r", "t", "s"), ("T", "no-slash", "t", "s"), ("T", "o/r", "", "s"),
               ("T", "o/r", "t\nx", "s"), ("T", "o/r", "t", " "), ("T", "o/r", "t", "x" * 9000)]
        for args in bad:
            with self.assertRaises(ExecutorError, msg=str(args[:3])):
                TaskSpec(*args)

    def test_credentials_refused(self):
        for text in ("use token: abc123", "Authorization: Bearer abcdefghijkl",
                     "ghp_" + "a" * 30, "AKIA" + "A" * 16,
                     "-----BEGIN RSA PRIVATE KEY-----"):
            with self.assertRaises(ExecutorError) as ctx:
                TaskSpec("T", "o/r", "t", text)
            self.assertEqual(ctx.exception.reason, "spec_contains_credential")


class SubmitTests(Base):
    def test_default_deny_without_authorizer(self):
        ex = KiroGitHubExecutor(self.ledger, api=GitHubApi(self.gh.runner))
        with self.assertRaises(NotAuthorized):
            ex.submit(spec())
        self.assertEqual((self.gh.log, self.kinds()), ([], []))

    def test_denied_authorizer_makes_no_call_and_no_record(self):
        with self.assertRaises(NotAuthorized):
            self.make(allow=False).submit(spec())
        self.assertEqual((self.gh.log, self.kinds()), ([], []))

    def test_success_writes_transaction_and_exact_spec(self):
        s = spec()
        handle = self.make(allow_public_repo=False).submit(s)
        self.assertEqual(handle["issue"], 1)
        self.assertEqual(self.kinds(), ["send_intent", "send_success", "executor_handle"])
        issue = self.gh.issues[0]
        self.assertEqual([l["name"] for l in issue["labels"]], ["kiro"])
        self.assertTrue(issue["body"].endswith(s.spec_text))
        marker = MARKER_RE.search(issue["body"])
        self.assertEqual((marker.group(1), marker.group(2)), ("T1", s.spec_sha256))
        writes = [c for c in self.gh.log if c[0] != "GET"]
        self.assertEqual(writes, [("POST", "repos/o/r/issues")])

    def test_second_submit_of_same_task_never_reaches_github(self):
        ex = self.make()
        ex.submit(spec())
        before = list(self.gh.log)
        with self.assertRaises(ExecutorError) as ctx:
            ex.submit(spec())
        self.assertEqual(ctx.exception.reason, "duplicate_submission")
        self.assertEqual(self.gh.log, before)
        self.assertEqual(len(self.gh.issues), 1)

    def test_comment_trigger_posts_slash_kiro_without_label(self):
        self.make(trigger="comment").submit(spec())
        self.assertEqual(self.gh.comments, [{"body": "/kiro"}])
        self.assertEqual(self.gh.issues[0]["labels"], [])

    def test_definite_http_4xx_is_failed_not_uncertain(self):
        self.gh.fail_next_post = ("http", 422)
        with self.assertRaises(ExecutorError) as ctx:
            self.make().submit(spec())
        self.assertEqual(ctx.exception.reason, "github_http_422")
        self.assertEqual(self.kinds(), ["send_intent", "send_failed"])

    def test_5xx_timeout_and_lost_response_are_uncertain(self):
        for n, failure in enumerate((("http", 502), ("timeout", None), ("lost", None))):
            ledger = os.path.join(self.tmp.name, "u%d.jsonl" % n)
            gh = FakeGitHub()
            gh.fail_next_post = failure
            ex = KiroGitHubExecutor(ledger, authorizer=lambda s: True,
                                    api=GitHubApi(gh.runner))
            with self.assertRaises(ExecutorError):
                ex.submit(spec())
            self.assertEqual([r["kind"] for r in file_log.read_records(ledger)],
                             ["send_intent", "send_uncertain"], str(failure))

    def test_429_is_uncertain_not_failed(self):
        self.gh.fail_next_post = ("http", 429)
        with self.assertRaises(ExecutorError):
            self.make().submit(spec())
        self.assertEqual(self.kinds(), ["send_intent", "send_uncertain"])

    def test_uncertain_is_never_resubmitted_automatically(self):
        self.gh.fail_next_post = ("lost", None)
        ex = self.make()
        with self.assertRaises(ExecutorError):
            ex.submit(spec())
        with self.assertRaises(ExecutorError) as ctx:
            ex.submit(spec())
        self.assertEqual(ctx.exception.reason, "duplicate_submission")
        self.assertEqual(len(self.gh.issues), 1)


class ReconcileTests(Base):
    def test_lost_response_found_by_marker(self):
        self.gh.fail_next_post = ("lost", None)
        ex = self.make()
        with self.assertRaises(ExecutorError):
            ex.submit(spec())
        self.assertEqual(ex.reconcile(spec()), "sent")
        self.assertIn("send_reconciled", self.kinds())
        self.assertEqual(len(self.gh.issues), 1)

    def test_not_found_stays_uncertain(self):
        self.gh.fail_next_post = ("timeout", None)
        ex = self.make()
        with self.assertRaises(ExecutorError):
            ex.submit(spec())
        self.assertEqual(ex.reconcile(spec()), "unknown")
        self.assertNotIn("send_reconciled", self.kinds())

    def test_marker_must_match_task_and_hash(self):
        self.gh.fail_next_post = ("lost", None)
        ex = self.make()
        with self.assertRaises(ExecutorError):
            ex.submit(spec())
        # Same task id but different spec text: the marker hash differs, so
        # the existing issue is not accepted as proof for this spec.
        self.assertEqual(ex.reconcile(spec(text="changed spec")), "unknown")
        self.assertNotIn("send_reconciled", self.kinds())
        self.assertEqual(ex.reconcile(spec("OTHER")), "not_uncertain")

    def test_crash_between_intent_and_outcome_becomes_uncertain(self):
        s = spec()
        file_log.send_intent(self.ledger, "P-1", s.message_id, s.nonce)
        self.assertEqual(self.make().reconcile(s), "unknown")
        self.assertEqual(self.kinds(), ["send_intent", "send_uncertain"])


class PreflightTests(Base):
    def refused(self, reason, **kw):
        with self.assertRaises(ExecutorError) as ctx:
            self.make(**kw).submit(spec())
        self.assertEqual(ctx.exception.reason, reason)
        self.assertEqual([c for c in self.gh.log if c[0] != "GET"], [])
        self.assertEqual(self.kinds(), ["send_intent", "send_failed"])

    def test_public_repo_refused_by_default(self):
        self.gh = FakeGitHub(private=False)
        self.refused("public_repo_refused")

    def test_public_repo_allowed_explicitly(self):
        self.gh = FakeGitHub(private=False)
        self.assertEqual(self.make(allow_public_repo=True).submit(spec())["issue"], 1)

    def test_no_push_permission(self):
        self.gh = FakeGitHub(push=False)
        self.refused("no_write_permission")

    def test_unprotected_default_branch_policy(self):
        self.gh = FakeGitHub(protected=False)
        self.refused("default_branch_unprotected", require_protected_default=True)
        self.assertEqual(self.make().submit(spec("T2"))["issue"], 1)


class StatusTests(Base):
    def submit(self, **kw):
        return self.make(**kw).submit(spec())

    def test_states(self):
        ex = self.make()
        handle = ex.submit(spec())
        self.assertEqual(ex.status(handle)["state"], "RUNNING")
        self.now[0] += 7200
        self.assertEqual(ex.status(handle)["state"], "NEEDS_ATTENTION_SUSPECTED")
        self.gh.add_pr(7, "Closes #1")
        self.assertEqual(ex.status(handle)["state"], "PR_OPEN")
        self.gh.pulls[0]["state"] = "closed"
        self.assertEqual(ex.status(handle)["state"], "FAILED")
        self.gh.pulls[0].update(merged_at="x", merged=True)
        self.assertEqual(ex.status(handle)["state"], "COMPLETED")

    def test_issue_closed_without_pr_is_failed(self):
        ex = self.make()
        handle = ex.submit(spec())
        self.gh.issues[0]["state"] = "closed"
        self.assertEqual(ex.status(handle)["state"], "FAILED")

    def test_pr_linking_is_exact(self):
        ex = self.make()
        handle = ex.submit(spec())
        self.gh.add_pr(2, "fixes #12 and #10")
        self.gh.add_pr(3, "unrelated #1x")
        self.assertEqual(ex.status(handle)["linked_pr_numbers"], [])
        self.gh.add_pr(4, "Resolves #1.")
        self.assertEqual(ex.status(handle)["linked_pr_numbers"], [4])

    def test_pr_linking_by_hidden_marker(self):
        ex = self.make()
        handle = ex.submit(spec())
        marker = MARKER_RE.search(self.gh.issues[0]["body"]).group(0)
        self.gh.add_pr(5, "description\n" + marker)
        self.assertEqual(ex.status(handle)["linked_pr_numbers"], [5])


class CollectTests(Base):
    n = 0

    def collect(self, checks=None, **pr):
        CollectTests.n += 1
        self.gh = FakeGitHub()
        self.ledger = os.path.join(self.tmp.name, "c%d.jsonl" % CollectTests.n)
        if checks:
            self.gh.check_runs["abc1234"] = checks
        ex = self.make()
        handle = ex.submit(spec())
        self.gh.add_pr(9, "Closes #1", **pr)
        return ex.collect(handle)["pull_requests"][0]

    def test_clean_branch_reports_isolation_and_review_required(self):
        pr = self.collect(files=("src/a.py", "tests/test_a.py"))
        self.assertTrue(all(v for k, v in pr["isolation"].items()))
        self.assertEqual((pr["files_changed"], pr["sensitive_paths_touched"]), (2, []))
        self.assertTrue(pr["review_required"])
        self.assertEqual(pr["url"], "https://github.com/o/r/pull/9")

    def test_isolation_violations_are_visible(self):
        pr = self.collect(head_ref="main")
        self.assertFalse(pr["isolation"]["head_is_not_default_branch"])
        pr = self.collect(repo="fork/r")
        self.assertFalse(pr["isolation"]["same_repository"])

    def test_sensitive_paths_flagged_for_human_review(self):
        pr = self.collect(files=("MANIFEST.json", "transport/extension/content.js",
                                 ".github/workflows/ci.yml", "docs/x.md"))
        self.assertEqual(pr["sensitive_paths_touched"],
                         [".github/workflows/ci.yml", "MANIFEST.json",
                          "transport/extension/content.js"])

    def test_check_conclusions_counted(self):
        pr = self.collect(checks=[{"conclusion": "success"}, {"conclusion": "failure"},
                                  {"conclusion": "success"}, {"status": "queued"}])
        self.assertEqual(pr["check_conclusions"], {"success": 2, "failure": 1, "queued": 1})

    def test_no_content_fields_leak_into_result(self):
        pr = self.collect(files=("a.py",))
        self.assertNotIn("patch", str(pr))
        self.assertFalse({"body", "diff", "patch"} & set(pr))


class RequestAllowlistTests(unittest.TestCase):
    def test_dangerous_requests_cannot_be_expressed(self):
        api = GitHubApi(lambda a, i=None: self.fail("must not reach gh"))
        for method, path in [
                ("PUT", "repos/o/r/pulls/1/merge"), ("DELETE", "repos/o/r/git/refs/heads/x"),
                ("POST", "repos/o/r/git/refs"), ("PATCH", "repos/o/r/issues/1"),
                ("POST", "repos/o/r/pulls/1/merge"), ("POST", "graphql"),
                ("GET", "user"), ("PUT", "repos/o/r/contents/x"),
                ("POST", "repos/o/r/pulls"), ("PATCH", "repos/o/r/branches/main/protection"),
                ("GET", "repos/o/r/actions/secrets")]:
            with self.assertRaises(ExecutorError, msg=method + path) as ctx:
                api.request(method, path, {})
            self.assertEqual(ctx.exception.reason, "request_not_allowed")

    def test_source_has_no_merge_close_or_push_code(self):
        source = (HERE / "kiro_github.py").read_text(encoding="utf-8")
        code = "\n".join(l for l in source.splitlines() if not l.lstrip().startswith("#"))
        for needle in ("shell=True", "git push", "/merge", "graphql", "state\": \"closed"):
            self.assertNotIn(needle, code.split('"""', 2)[-1])


class BridgeTests(Base):
    """Real RC14 ApprovalStore, driven the way tests/test_approvals.py does."""

    def setUp(self):
        super().setUp()
        sys.path.insert(0, str(ROOT / "approvals"))
        from approvals import ApprovalStore, local_page_credential
        self.store = ApprovalStore(os.path.join(self.tmp.name, "approvals.json"))
        self.cred = local_page_credential

    def approved(self, s, trigger="label"):
        params = approval_bridge.operation_params(s, "kiro_web_github", trigger)
        created = self.store.create_decision(
            project_id="P-1", operation_id="OP-" + s.task_id, operation_params=params,
            options=["dispatch", "skip"], recommended_option="dispatch",
            evidence=["spec hash " + s.spec_sha256[:12]], cost="AUD 0", risk="low",
            recommendation="dispatch", approver="leo", ttl_seconds=3600)
        session = self.store.register_page_session("leo")
        nonce = self.store._load()["decisions"][created["decision_id"]]["page_nonce"]
        ok, reason = self.store.approve(created["decision_id"], created["token"], "dispatch",
                                        self.cred(session["session_token"], nonce, "leo"))
        self.assertTrue(ok, reason)
        return created

    def test_approved_spec_submits_once_only(self):
        s = spec()
        created = self.approved(s)
        auth = approval_bridge.make_authorizer(self.store, created["decision_id"],
                                               "OP-T1", "kiro_web_github", "label")
        ex = KiroGitHubExecutor(self.ledger, authorizer=auth, api=GitHubApi(self.gh.runner))
        self.assertEqual(ex.submit(s)["issue"], 1)
        again = KiroGitHubExecutor(self.ledger, authorizer=auth, api=GitHubApi(self.gh.runner))
        with self.assertRaises(NotAuthorized):
            again.submit(spec("T1", text=s.spec_text))
        self.assertEqual(len(self.gh.issues), 1)

    def test_changed_spec_needs_new_approval(self):
        created = self.approved(spec())
        auth = approval_bridge.make_authorizer(self.store, created["decision_id"],
                                               "OP-T1", "kiro_web_github", "label")
        ex = KiroGitHubExecutor(self.ledger, authorizer=auth, api=GitHubApi(self.gh.runner))
        with self.assertRaises(NotAuthorized):
            ex.submit(spec(text="a different task than was approved"))
        self.assertEqual(self.gh.issues, [])

    def test_unapproved_decision_is_refused(self):
        s = spec()
        params = approval_bridge.operation_params(s, "kiro_web_github", "label")
        created = self.store.create_decision(
            project_id="P-1", operation_id="OP-T1", operation_params=params,
            options=["dispatch", "skip"], recommended_option="dispatch", evidence=["e"],
            cost="AUD 0", risk="low", recommendation="dispatch", approver="leo",
            ttl_seconds=3600)
        auth = approval_bridge.make_authorizer(self.store, created["decision_id"],
                                               "OP-T1", "kiro_web_github", "label")
        with self.assertRaises(NotAuthorized):
            KiroGitHubExecutor(self.ledger, authorizer=auth,
                               api=GitHubApi(self.gh.runner)).submit(s)

    def test_trigger_is_part_of_what_was_approved(self):
        s = spec()
        created = self.approved(s, trigger="label")
        auth = approval_bridge.make_authorizer(self.store, created["decision_id"],
                                               "OP-T1", "kiro_web_github", "comment")
        with self.assertRaises(NotAuthorized):
            KiroGitHubExecutor(self.ledger, authorizer=auth, trigger="comment",
                               api=GitHubApi(self.gh.runner)).submit(s)


class CoreIsolationTests(unittest.TestCase):
    def test_relay_core_never_imports_executors(self):
        banned = {"executor_base", "kiro_github", "approval_bridge", "fake_gh"}
        for path in ROOT.rglob("*.py"):
            if path.relative_to(ROOT).parts[0] in ("experimental", ".git"):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name.split(".")[0] for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module.split(".")[0]]
                self.assertFalse(set(names) & banned, str(path))

    def test_core_files_unchanged_by_executors(self):
        run_py = (ROOT / "orchestrator/run.py").read_text(encoding="utf-8")
        self.assertIn('EXECUTION_WHITELIST = ("write_file",)', run_py)


if __name__ == "__main__":
    unittest.main()
