"""RC15 candidate 2, P0-B: a provably unsent task must not block a repository for good,
an unknown outcome must stay UNCERTAIN, and the only way to free a stuck slot is the
approved, audited, evidence-checked operator release. Simulated GitHub; real ledger,
real locks, real ApprovalStore for the end-to-end part. No live GitHub or Kiro.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in ("executors", "orchestrator", "approvals"):
    sys.path.insert(0, str(ROOT / _p))
sys.path.insert(0, str(HERE))

import file_log  # noqa: E402
import executor_base  # noqa: E402
from executor_base import (ExecutorError, NotAuthorized, TaskSpec, open_tasks,  # noqa: E402
                           release_eligibility, task_states)
from fake_gh import FakeGitHub  # noqa: E402
from kiro_github import GitHubApi, KiroGitHubExecutor  # noqa: E402
from test_executor_dispatch import POC_REPO, Env, call  # noqa: E402
import executor_dispatch  # noqa: E402


def spec(task_id="T1"):
    return TaskSpec(task_id, "o/r", "Add test for X", "Add a unit test for X.\nNothing else.",
                    project_id="P-1")


class Counter:
    """One-time approval stand-in: True exactly once, counts every call."""

    def __init__(self, allow=True):
        self.calls, self.allow, self.used = 0, allow, False

    def __call__(self, _spec):
        self.calls += 1
        if not self.allow or self.used:
            return False
        self.used = True
        return True


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = os.path.join(self.tmp.name, "exec.jsonl")
        self.gh = FakeGitHub()

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, runner=None, authorizer=None, **kw):
        return KiroGitHubExecutor(self.ledger, authorizer=authorizer or Counter(),
                                  api=GitHubApi(runner or self.gh.runner), **kw)

    def kinds(self, mid="exec-T1"):
        return [r["kind"] for r in file_log.read_records(self.ledger) if r.get("message_id") == mid]

    def crash_after_intent(self, ex, s):
        """What a process killed between intent and first write leaves behind."""
        ex._reserve(s)
        ex._set_state(s.message_id, "PREPARED", repo=s.repo)

    def assert_slot_free(self, mid="exec-T1"):
        self.assertEqual(open_tasks(self.ledger, "o/r"), [])
        self.assertEqual(task_states(self.ledger)[mid], "FAILED")
        self.assertNotIn(mid, file_log.pending_intents(self.ledger))
        self.assertTrue(file_log.verify_log(self.ledger)["ok"])


# --- state A: provably not sent ---------------------------------------------------
class StateATests(Base):
    def test_gh_unavailable_is_failed_and_frees_the_slot(self):
        def missing(args, input_text=None):
            raise FileNotFoundError("gh")
        with self.assertRaises(ExecutorError) as ctx:
            self.make(missing).submit(spec())
        self.assertEqual(ctx.exception.reason, "gh_unavailable")
        self.assert_slot_free()
        self.assertNotIn("executor_write_attempt", self.kinds())

    def test_preflight_timeout_is_failed(self):
        def slow(args, input_text=None):
            raise subprocess.TimeoutExpired("gh", 30)
        with self.assertRaises(ExecutorError) as ctx:
            self.make(slow).submit(spec())
        self.assertEqual(ctx.exception.reason, "github_timeout")
        self.assert_slot_free()

    def test_unexpected_exception_before_the_write_is_failed(self):
        def broken(args, input_text=None):
            if args[2] == "GET":
                raise KeyError("odd")  # not an ExecutorError, before the marker
            return self.gh.runner(args, input_text)
        with self.assertRaises(ExecutorError) as ctx:
            self.make(broken).submit(spec())
        self.assertEqual(ctx.exception.reason, "unexpected_error")
        self.assert_slot_free()

    def test_preflight_ok_but_gh_cannot_start_for_the_write(self):
        def no_spawn_for_post(args, input_text=None):
            if args[2] == "POST":
                raise PermissionError("gh")
            return self.gh.runner(args, input_text)
        with self.assertRaises(ExecutorError):
            self.make(no_spawn_for_post).submit(spec())
        self.assertIn("executor_write_attempt", self.kinds())  # marker precedes every write
        self.assert_slot_free()
        self.assertEqual(self.gh.issues, [])

    def test_marker_cannot_be_written_so_nothing_is_written_remotely(self):
        ex = self.make()
        original = file_log.append_record

        def refuse_marker(path, record):
            if record.get("kind") == "executor_write_attempt":
                raise OSError("disk full")
            return original(path, record)
        file_log.append_record = refuse_marker
        try:
            with self.assertRaises(ExecutorError) as ctx:
                ex.submit(spec())
        finally:
            file_log.append_record = original
        self.assertEqual(ctx.exception.reason, "ledger_unwritable")
        self.assertFalse(any(m == "POST" for m, _ in self.gh.log))
        self.assert_slot_free()


# --- states B and C: unknown stays UNCERTAIN ------------------------------------------
class UnknownOutcomeTests(Base):
    def test_write_sent_receipt_lost_stays_uncertain_and_is_not_releasable(self):
        self.gh.fail_next_post = ("lost", None)  # server created it, the answer never came
        ex = self.make()
        with self.assertRaises(ExecutorError):
            ex.submit(spec())
        self.assertEqual(task_states(self.ledger)["exec-T1"], "UNCERTAIN")
        self.assertEqual(open_tasks(self.ledger, "o/r"), ["exec-T1"])
        release = Counter()
        with self.assertRaises(ExecutorError) as ctx:
            ex.release(spec(), release, "operator thinks it failed")
        self.assertEqual(ctx.exception.reason, "write_was_attempted_use_reconcile")
        self.assertEqual(release.calls, 0)  # refusal consumed no approval
        self.assertEqual(ex.reconcile(spec()), "sent")  # reliable remote evidence settles it
        self.assertEqual(task_states(self.ledger)["exec-T1"], "SUBMITTED")
        self.assertEqual(len(self.gh.issues), 1)  # never resent

    def test_issue_created_but_comment_trigger_failed_stays_uncertain(self):
        ex = self.make(trigger="comment")
        original = self.gh.runner

        def comment_fails(args, input_text=None):
            if args[2] == "POST" and args[3].endswith("/comments"):
                return 1, json.dumps({"message": "x", "status": "422"}), "gh: (HTTP 422)"
            return original(args, input_text)
        ex.api = GitHubApi(comment_fails)
        with self.assertRaises(ExecutorError):
            ex.submit(spec())
        self.assertEqual(task_states(self.ledger)["exec-T1"], "UNCERTAIN")
        with self.assertRaises(ExecutorError) as ctx:
            ex.release(spec(), Counter(), "x")
        self.assertEqual(ctx.exception.reason, "write_was_attempted_use_reconcile")

    def test_unknown_with_empty_remote_and_failing_query_stays_uncertain(self):
        self.gh.fail_next_post = ("timeout", None)  # request may or may not have landed
        ex = self.make()
        with self.assertRaises(ExecutorError):
            ex.submit(spec())
        self.assertEqual(ex.reconcile(spec()), "unknown")  # empty result proves nothing
        broken = self.make(lambda a, i=None: (_ for _ in ()).throw(subprocess.TimeoutExpired("gh", 1)))
        with self.assertRaises(ExecutorError):
            broken.reconcile(spec())
        for attempt in (ex, broken):
            with self.assertRaises(ExecutorError):
                attempt.release(spec(), Counter(), "x")
        self.assertEqual(task_states(self.ledger)["exec-T1"], "UNCERTAIN")
        self.assertEqual(open_tasks(self.ledger, "o/r"), ["exec-T1"])


# --- the operator release path ------------------------------------------------------
class ReleaseTests(Base):
    def test_crash_between_intent_and_write_is_releasable_once(self):
        ex = self.make()
        self.crash_after_intent(ex, spec())
        self.assertEqual(open_tasks(self.ledger, "o/r"), ["exec-T1"])  # the reported blockage
        with self.assertRaises(ExecutorError) as ctx:
            self.make().submit(spec("T2"))
        self.assertEqual(ctx.exception.reason, "open_task_limit")
        approval = Counter()
        result = ex.release(spec(), approval, "process killed during preflight")
        self.assertEqual((result["state"], result["resubmitted"], approval.calls), ("FAILED", False, 1))
        self.assert_slot_free()
        self.assertEqual(self.gh.issues, [])
        record = [r for r in file_log.read_records(self.ledger) if r["kind"] == "executor_release"][0]
        self.assertEqual(record["evidence"]["write_attempt_marker"], "absent")
        # replay: the same (or any) approval cannot release it again
        with self.assertRaises(ExecutorError) as ctx:
            ex.release(spec(), Counter(), "again")
        self.assertEqual(ctx.exception.reason, "outcome_already_recorded")
        # the slot really is free
        self.make().submit(spec("T2"))
        self.assertEqual(len(self.gh.issues), 1)

    def test_crash_after_the_marker_is_not_releasable(self):
        ex = self.make()
        self.crash_after_intent(ex, spec())
        ex.mark_write_attempt(spec())
        with self.assertRaises(ExecutorError) as ctx:
            ex.release(spec(), Counter(), "x")
        self.assertEqual(ctx.exception.reason, "write_was_attempted_use_reconcile")

    def test_uncertain_from_reconcile_after_crash_is_releasable_via_reconciled_failed(self):
        ex = self.make()
        self.crash_after_intent(ex, spec())
        self.assertEqual(ex.reconcile(spec()), "unknown")  # marks it UNCERTAIN (crash)
        self.assertEqual(task_states(self.ledger)["exec-T1"], "UNCERTAIN")
        ex.release(spec(), Counter(), "crash before any write")
        self.assert_slot_free()
        rec = [r for r in file_log.read_records(self.ledger) if r["kind"] == "send_reconciled"][0]
        self.assertEqual((rec["status"], rec["reason"]), ("failed", "operator_release_no_write_attempt"))

    def test_remote_issue_found_despite_no_marker_refuses_release(self):
        ex = self.make()
        self.crash_after_intent(ex, spec())
        self.gh._create_issue({"title": "x", "body": ex._body(spec())})  # unlabelled marker issue
        approval = Counter()
        with self.assertRaises(ExecutorError) as ctx:
            ex.release(spec(), approval, "x")
        self.assertEqual(ctx.exception.reason, "remote_task_exists_use_reconcile")
        self.assertEqual(approval.calls, 0)

    def test_remote_query_failure_refuses_release(self):
        ex = self.make()
        self.crash_after_intent(ex, spec())
        ex.api = GitHubApi(lambda a, i=None: (_ for _ in ()).throw(subprocess.TimeoutExpired("gh", 1)))
        approval = Counter()
        with self.assertRaises(ExecutorError) as ctx:
            ex.release(spec(), approval, "x")
        self.assertEqual((ctx.exception.reason, approval.calls), ("remote_check_failed", 0))
        self.assertEqual(open_tasks(self.ledger, "o/r"), ["exec-T1"])

    def test_release_needs_the_approval(self):
        ex = self.make()
        self.crash_after_intent(ex, spec())
        with self.assertRaises(NotAuthorized):
            ex.release(spec(), Counter(allow=False), "x")
        with self.assertRaises(NotAuthorized):
            ex.release(spec(), None, "x")
        self.assertEqual(open_tasks(self.ledger, "o/r"), ["exec-T1"])
        self.assertNotIn("executor_release", self.kinds())
        with self.assertRaises(ExecutorError):
            ex.release(spec(), Counter(), "")  # a reason is mandatory

    def test_legacy_task_without_the_marker_protocol_is_never_releasable(self):
        file_log.send_intent(self.ledger, "P-1", "exec-T1", spec().nonce,
                             content_hash=spec().spec_sha256)  # pre-fix code: no protocol field
        file_log.mark_uncertain(self.ledger, "exec-T1", "github_error")
        with self.assertRaises(ExecutorError) as ctx:
            self.make().release(spec(), Counter(), "x")
        self.assertEqual(ctx.exception.reason, "legacy_task_no_marker_protocol")

    def test_ledger_tampering_is_refused(self):
        ex = self.make()
        self.crash_after_intent(ex, spec())
        ex.mark_write_attempt(spec())
        lines = Path(self.ledger).read_text(encoding="utf-8").splitlines(True)
        Path(self.ledger).write_text("".join(l for l in lines if "executor_write_attempt" not in l),
                                     encoding="utf-8")  # someone deletes the marker line
        approval = Counter()
        with self.assertRaises(ExecutorError) as ctx:
            ex.release(spec(), approval, "x")
        # Tail deletion keeps seq monotonic; the independent journal still has the attempt.
        self.assertEqual((ctx.exception.reason, approval.calls), ("write_was_attempted_use_reconcile", 0))

    def test_deleting_a_middle_ledger_line_breaks_integrity(self):
        ex = self.make()
        self.crash_after_intent(ex, spec())
        file_log.append_record(self.ledger, {"kind": "note", "message_id": "other"})
        lines = Path(self.ledger).read_text(encoding="utf-8").splitlines(True)
        del lines[1]  # the PREPARED state line
        Path(self.ledger).write_text("".join(lines), encoding="utf-8")
        with self.assertRaises(ExecutorError) as ctx:
            ex.release(spec(), Counter(), "x")
        self.assertEqual(ctx.exception.reason, "ledger_integrity_failed")

    def test_journal_damage_or_loss_fails_closed(self):
        ex = self.make()
        self.crash_after_intent(ex, spec())
        journal = executor_base.attempts_journal_path(self.ledger)
        Path(journal).write_text("not json\n", encoding="utf-8")
        with self.assertRaises(ExecutorError) as ctx:
            ex.release(spec(), Counter(), "x")
        self.assertEqual(ctx.exception.reason, "attempt_journal_corrupt")
        os.remove(journal)
        ex.mark_write_attempt(spec("T9"))   # some other task attempted a write...
        os.remove(journal)                  # ...and the journal vanished
        with self.assertRaises(ExecutorError) as ctx:
            ex.release(spec(), Counter(), "x")
        self.assertEqual(ctx.exception.reason, "attempt_journal_inconsistent")

    def test_both_local_records_erased_but_the_write_landed_is_still_refused(self):
        self.gh.fail_next_post = ("lost", None)
        ex = self.make()
        with self.assertRaises(ExecutorError):
            ex.submit(spec())
        os.remove(executor_base.attempts_journal_path(self.ledger))
        recs = [r for r in file_log.read_records(self.ledger)]
        # rewrite the ledger as if the marker and outcome never existed (renumbered: integrity ok)
        os.remove(self.ledger)
        for r in recs:
            if r["kind"] in ("send_intent",):
                file_log.send_intent(self.ledger, r["project_id"], r["message_id"], r["nonce"],
                                     content_hash=r["content_sha256"], content_len=r["content_len"],
                                     extra={"executor": r["executor"], "write_marker_protocol": 1})
        with self.assertRaises(ExecutorError) as ctx:
            ex.release(spec(), Counter(), "x")
        self.assertEqual(ctx.exception.reason, "remote_task_exists_use_reconcile")

    def test_spec_must_match_the_recorded_intent(self):
        ex = self.make()
        self.crash_after_intent(ex, spec())
        other = TaskSpec("T1", "o/r", "Add test for X", "A different text.", project_id="P-1")
        with self.assertRaises(ExecutorError) as ctx:
            ex.release(other, Counter(), "x")
        self.assertEqual(ctx.exception.reason, "spec_does_not_match_intent")

    def test_eligibility_rules_are_exhaustive(self):
        base = [{"kind": "send_intent", "message_id": "m", "write_marker_protocol": 1,
                 "executor": "kiro_web_github"}]
        self.assertIsNone(release_eligibility(base, "m", "kiro_web_github"))
        for extra, why in ((("executor_write_attempt",), "write_was_attempted_use_reconcile"),
                           (("executor_handle",), "task_has_handle"),
                           (("send_success",), "outcome_already_recorded"),
                           (("send_failed",), "outcome_already_recorded"),
                           (("send_uncertain", "send_reconciled"), "outcome_already_recorded")):
            recs = base + [{"kind": k, "message_id": "m"} for k in extra]
            self.assertEqual(release_eligibility(recs, "m", "kiro_web_github"), why, extra)
        self.assertEqual(release_eligibility(base, "m", "other_executor"), "legacy_task_no_marker_protocol")
        self.assertEqual(release_eligibility([], "m", "kiro_web_github"), "no_intent")
        done = base + [{"kind": "executor_state", "message_id": "m", "state": "SUBMITTED"}]
        self.assertEqual(release_eligibility(done, "m", "kiro_web_github"), "state_not_releasable:SUBMITTED")


class ConcurrencyTests(Base):
    def test_release_refused_while_the_submitting_process_is_alive(self):
        entered, proceed = threading.Event(), threading.Event()

        def stalls_in_preflight(args, input_text=None):
            if args[2] == "GET" and not proceed.is_set():
                entered.set()
                proceed.wait(10)
            return self.gh.runner(args, input_text)
        submitter = self.make(stalls_in_preflight)
        errors = []
        worker = threading.Thread(target=lambda: errors.append(
            submitter.submit(spec())), daemon=True)
        worker.start()
        self.assertTrue(entered.wait(10))
        approval = Counter()
        try:
            with self.assertRaises(ExecutorError) as ctx:
                self.make().release(spec(), approval, "looks stuck")
            self.assertEqual((ctx.exception.reason, approval.calls), ("submission_in_progress", 0))
        finally:
            proceed.set()
            worker.join(10)
        self.assertEqual(task_states(self.ledger)["exec-T1"], "SUBMITTED")
        self.assertEqual(len(self.gh.issues), 1)

    def test_concurrent_submissions_to_one_repo_admit_exactly_one(self):
        results = []
        barrier = threading.Barrier(4)

        def go(task):
            ex = self.make()
            barrier.wait()
            try:
                ex.submit(spec(task))
                results.append("ok")
            except ExecutorError as error:
                results.append(error.reason)
        threads = [threading.Thread(target=go, args=("C%d" % i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(20)
        self.assertEqual(sorted(results), ["ok", "open_task_limit", "open_task_limit", "open_task_limit"])
        self.assertEqual(len(self.gh.issues), 1)

    def test_concurrent_releases_release_once(self):
        ex = self.make()
        self.crash_after_intent(ex, spec())
        outcomes = []
        barrier = threading.Barrier(3)

        def go():
            barrier.wait()
            try:
                self.make().release(spec(), Counter(), "crash")
                outcomes.append("released")
            except ExecutorError as error:
                outcomes.append(error.reason)
        threads = [threading.Thread(target=go) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(20)
        self.assertEqual(outcomes.count("released"), 1, outcomes)
        self.assertEqual(len([r for r in file_log.read_records(self.ledger)
                              if r["kind"] == "executor_release"]), 1)


class NoBackdoorTests(unittest.TestCase):
    def test_only_two_code_paths_settle_an_uncertain_task(self):
        src = (ROOT / "executors" / "executor_base.py").read_text(encoding="utf-8")
        # reconcile (remote evidence -> "sent") and _release_locked (no marker -> "failed")
        self.assertEqual(src.count("file_log.send_reconciled("), 2)
        body = src.split("def _release_locked")[1].split("\n    def ")[0]
        for guard in ("release_check(spec)", "_find_existing_anywhere(spec)", "authorize(spec)"):
            self.assertIn(guard, body)
        self.assertLess(body.index("release_check(spec)"), body.index("authorize(spec)"))
        self.assertLess(body.index("_find_existing_anywhere(spec)"), body.index("authorize(spec)"))
        self.assertEqual(src.count("self._release_locked("), 1)
        release = src.split("    def release(self")[1].split("\n    def ")[0]
        self.assertIn("inflight_lock_path", release)
        self.assertIn(".submit.lock", release)

    def test_dispatch_has_no_unapproved_release(self):
        src = (ROOT / "orchestrator" / "executor_dispatch.py").read_text(encoding="utf-8")
        self.assertEqual(src.count(".release(spec"), 1)
        self.assertIn("make_release_authorizer", src.split("def release(")[1])


# --- end to end through run.py execute with the real approval gate ------------------------
class EndToEndReleaseTests(Env):
    def crash_first_submission(self):
        self.config()
        path, params, _ = self.prepare()
        created = self.decide(params)
        original = self.gh.runner

        def killed(args, input_text=None):
            raise KeyboardInterrupt  # BaseException: like the process dying mid-preflight
        self.runner.executor_api = GitHubApi(killed)
        with self.assertRaises(KeyboardInterrupt):
            self.execute(created, path)
        self.runner.executor_api = GitHubApi(original)
        return path, params

    def test_crash_release_and_the_repo_is_usable_again(self):
        path, params = self.crash_first_submission()
        ledger = executor_dispatch._paths(self.runner)["ledger"]("kiro_web_github")
        self.assertEqual(open_tasks(ledger, POC_REPO), ["exec-T1"])
        code, out = call(self.runner.executor_command, type("A", (), {
            "command": "executor-release-check", "project_id": "P-EXEC", "params_file": path})())
        self.assertEqual((out["eligible"], out["reason"]), (True, "eligible"))
        code, out = executor_dispatch.prepare_release(self.runner, "P-EXEC", path, "killed during preflight")
        self.assertEqual(code, 0, out)
        rel_path = os.path.join(self.runner.state_dir, out["params_file"])
        rel_params = json.loads(Path(rel_path).read_text(encoding="utf-8"))
        self.assertEqual(rel_params["action"], "executor_release")
        # the task's own (consumed) approval cannot release it
        before = self.executions()
        task_decision = self.decide(params, op="OP-T")
        code, out = self.execute(task_decision, rel_path, op="OP-T")
        self.assertEqual(out["reason"], "approval_refused")
        # an unapproved release decision cannot either
        pending = self.decide(rel_params, approve=False, op="OP-R0")
        code, out = self.execute(pending, rel_path, op="OP-R0")
        self.assertEqual(out["reason"], "approval_refused")
        self.assertEqual(open_tasks(ledger, POC_REPO), ["exec-T1"])
        # the approved release decision works exactly once
        good = self.decide(rel_params, op="OP-R")
        code, out = self.execute(good, rel_path, op="OP-R")
        self.assertEqual((code, out["status"], out["resubmitted"]), (0, "released", False), out)
        self.assertEqual(self.executions(), before + 1)
        self.assertEqual(open_tasks(ledger, POC_REPO), [])
        self.assertEqual(self.issues(), 0)
        code, out = self.execute(good, rel_path, op="OP-R")  # replay
        self.assertEqual(out["status"], "refused")
        self.assertEqual(self.executions(), before + 1)
        # the original task cannot be resubmitted, even with a fresh approval, and burns none
        fresh = self.decide(params, op="OP-2")
        code, out = self.execute(fresh, path, op="OP-2")
        self.assertEqual(out["reason"], "duplicate_submission")
        self.assertEqual(self.executions(), before + 1)
        # a new task on the same repository is admitted
        path2, params2, _ = self.prepare(task="T2")
        code, out = self.execute(self.decide(params2, op="OP-3"), path2, op="OP-3")
        self.assertEqual((code, out["status"]), (0, "submitted"), out)

    def test_release_is_refused_in_discussion_mode_and_when_executors_are_disabled(self):
        path, params = self.crash_first_submission()
        code, out = executor_dispatch.prepare_release(self.runner, "P-EXEC", path, "crash")
        rel_path = os.path.join(self.runner.state_dir, out["params_file"])
        rel_params = json.loads(Path(rel_path).read_text(encoding="utf-8"))
        good = self.decide(rel_params, op="OP-R")
        Path(self.runner.state_dir, "executors.json").write_text(json.dumps({"enabled": False}),
                                                                 encoding="utf-8")
        code, out = self.execute(good, rel_path, op="OP-R")
        self.assertEqual(out["reason"], "executors_disabled")
        self.config()
        call(self.runner.set_mode, "P-EXEC", "discussion")
        code, out = self.execute(good, rel_path, op="OP-R")
        self.assertEqual(out["reason"], "mode_is_discussion")

    def test_prepare_release_refuses_an_uncertain_task_with_a_marker(self):
        self.config()
        path, params, _ = self.prepare()
        self.gh.fail_next_post = ("lost", None)
        code, out = self.execute(self.decide(params), path)
        self.assertEqual(out["status"], "uncertain")
        code, out = executor_dispatch.prepare_release(self.runner, "P-EXEC", path, "x")
        self.assertEqual(out["reason"], "write_was_attempted_use_reconcile")
        self.assertFalse(os.path.exists(os.path.join(
            self.runner.state_dir, "projects", "P-EXEC", "executor", "T1.release.params.json")))


if __name__ == "__main__":
    unittest.main()
