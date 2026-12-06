"""Heartbeat, timeout detection, bounded polling and resume for executors (core, simulated)."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in ("executors", "orchestrator", "approvals", "transport"):
    sys.path.insert(0, str(ROOT / _p))
sys.path.insert(0, str(HERE))

import executor_dispatch  # noqa: E402
import file_log  # noqa: E402
import run as run_module  # noqa: E402
from executor_base import ExecutorError, TaskSpec, task_states  # noqa: E402
from fake_gh import FakeGitHub  # noqa: E402
from kiro_github import GitHubApi, KiroGitHubExecutor  # noqa: E402
from supervision import TaskMonitor  # noqa: E402


def spec(task="T1", repo="o/r"):
    return TaskSpec(task, repo, "title", "Add a test for X.", project_id="P-1")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = os.path.join(self.tmp.name, "k.jsonl")
        self.gh = FakeGitHub()
        self.now = [1000.0]
        self.executor = KiroGitHubExecutor(self.ledger, authorizer=lambda s: True,
                                           api=GitHubApi(self.gh.runner), clock=lambda: self.now[0],
                                           max_open_per_repo=5)
        # Tests that expect a poll to SUCCEED must not race the wall clock: a fake status call that
        # is merely slow on a busy runner is not a hang. 30 s still bounds a real hang. The product
        # default (20 s, executor_dispatch) is unchanged; the timeout path is tested on its own
        # monitor below, with a worker held deterministically by an Event.
        self.mon = self.monitor(poll_budget=30)

    def monitor(self, poll_budget):
        return TaskMonitor(self.ledger, clock=lambda: self.now[0], stale_after=600,
                           task_timeout=7200, max_poll_failures=3, poll_budget=poll_budget)

    def tearDown(self):
        self.tmp.cleanup()

    def submit(self, task="T1"):
        return self.executor.submit(spec(task))


class AssessTests(Base):
    def test_fresh_task_polls_then_stalls_then_times_out(self):
        self.submit()
        self.assertEqual(self.mon.assess("exec-T1")["action"], "poll")
        self.now[0] += 700
        verdict = self.mon.assess("exec-T1")
        self.assertEqual((verdict["action"], verdict["stalled"]), ("poll", True))
        self.now[0] += 7200
        verdict = self.mon.assess("exec-T1")
        self.assertEqual((verdict["action"], verdict["deadline_exceeded"]), ("operator_review", True))

    def test_heartbeat_resets_stall(self):
        self.submit()
        self.now[0] += 700
        self.mon.heartbeat("exec-T1", "poll_ok")
        self.assertFalse(self.mon.assess("exec-T1")["stalled"])

    def test_terminal_task_needs_nothing(self):
        handle = self.submit()
        self.gh.issues[0]["state"] = "closed"
        self.executor.status(handle, "exec-T1")
        self.assertEqual(self.mon.assess("exec-T1")["action"], "none")

    def test_uncertain_and_crashed_intents_need_reconcile(self):
        self.gh.fail_next_post = ("timeout", None)
        with self.assertRaises(ExecutorError):
            self.submit("T1")
        self.assertEqual(self.mon.assess("exec-T1")["action"], "reconcile")
        file_log.send_intent(self.ledger, "P-1", "exec-T2", "exec-T2-abc")
        self.assertEqual(self.mon.assess("exec-T2")["action"], "reconcile")

    def test_unknown_task(self):
        self.assertEqual(self.mon.assess("exec-nope")["action"], "unknown_task")

    def test_timed_out_task_stays_open_and_blocks_a_second_dispatch(self):
        self.executor.max_open_per_repo = 1
        self.submit()
        self.now[0] += 99999
        self.assertEqual(self.mon.assess("exec-T1")["action"], "operator_review")
        self.assertEqual(task_states(self.ledger)["exec-T1"], "SUBMITTED")  # not auto-failed
        with self.assertRaises(ExecutorError) as ctx:
            self.submit("T2")
        self.assertEqual(ctx.exception.reason, "open_task_limit")


class PollTests(Base):
    def test_successful_poll_records_heartbeat_and_state(self):
        handle = self.submit()
        self.assertEqual(self.mon.poll_once(self.executor, "exec-T1", handle),
                         {"poll": "ok", "state": "SUBMITTED"})  # no start evidence yet: not RUNNING
        self.gh.kiro_starts(1)
        self.assertEqual(self.mon.poll_once(self.executor, "exec-T1", handle)["state"], "RUNNING")
        self.assertEqual(task_states(self.ledger)["exec-T1"], "RUNNING")
        self.assertEqual(self.mon.tasks()["exec-T1"]["last_poll_ok"], 1000.0)

    def test_hung_status_call_returns_within_the_budget(self):
        self.mon = self.monitor(poll_budget=0.3)
        handle = self.submit()
        release = threading.Event()
        original = self.executor._status
        self.executor._status = lambda h: (release.wait(5), original(h))[1]
        started = time.monotonic()
        result = self.mon.poll_once(self.executor, "exec-T1", handle)
        elapsed = time.monotonic() - started
        release.set()
        self.mon.last_worker.join(5)  # the abandoned worker finishes; do not race tearDown
        self.assertEqual(result, {"poll": "timeout"})
        self.assertLess(elapsed, 2.0)
        self.assertEqual(self.mon.tasks()["exec-T1"]["consecutive_poll_failures"], 1)

    def test_errors_never_raise_and_degrade_after_repeated_failures(self):
        handle = self.submit()
        self.executor._status = lambda h: (_ for _ in ()).throw(ExecutorError("github_timeout"))
        for _ in range(3):
            result = self.mon.poll_once(self.executor, "exec-T1", handle)
            self.assertEqual(result, {"poll": "error", "reason": "github_timeout"})
        self.assertEqual(self.mon.assess("exec-T1")["action"], "check_connectivity")
        self.executor._status = lambda h: (_ for _ in ()).throw(RuntimeError("boom"))
        self.assertEqual(self.mon.poll_once(self.executor, "exec-T1", handle)["reason"], "unexpected_error")

    def test_recovery_after_failures(self):
        handle = self.submit()
        broken = self.executor._status
        self.executor._status = lambda h: (_ for _ in ()).throw(ExecutorError("github_timeout"))
        self.mon.poll_once(self.executor, "exec-T1", handle)
        self.executor._status = broken
        self.assertEqual(self.mon.poll_once(self.executor, "exec-T1", handle)["poll"], "ok")
        self.assertEqual(self.mon.tasks()["exec-T1"]["consecutive_poll_failures"], 0)
        self.assertEqual(self.mon.assess("exec-T1")["action"], "poll")


class SweepTests(Base):
    def test_sweep_is_bounded_resumable_and_fair(self):
        for n in range(3):
            self.executor.submit(spec("T%d" % n))
        calls = []
        original = self.executor._status
        self.executor._status = lambda h: (calls.append(h["issue"]), original(h))[1]
        first = self.mon.sweep(self.executor, total_budget=0.0)
        self.assertEqual(len(first["deferred_to_next_pass"]), 3)
        self.assertEqual(calls, [])
        # a pass with budget polls everything; a crash half way is simply re-run
        boom = {"n": 0}

        def flaky(h):
            boom["n"] += 1
            if boom["n"] == 2:
                raise ExecutorError("github_timeout")
            return original(h)
        self.executor._status = flaky
        second = self.mon.sweep(self.executor, total_budget=30)
        self.assertEqual([t.get("poll") for t in second["tasks"]], ["ok", "error", "ok"])
        self.executor._status = original
        third = self.mon.sweep(self.executor, total_budget=30)
        self.assertEqual({t.get("poll") for t in third["tasks"]}, {"ok"})
        self.assertEqual(self.mon.tasks()["exec-T1"]["consecutive_poll_failures"], 0)

    def test_sweep_never_changes_remote_state(self):
        self.submit()
        before = [c for c in self.gh.log if c[0] != "GET"]
        self.mon.sweep(self.executor, total_budget=10)
        self.assertEqual([c for c in self.gh.log if c[0] != "GET"], before)

    def test_open_task_without_a_handle_is_sent_to_reconcile_not_polled(self):
        file_log.send_intent(self.ledger, "P-1", "exec-T9", "exec-T9-abc")
        file_log.send_confirm(self.ledger, "exec-T9", "sent")
        file_log.append_record(self.ledger, {"kind": "executor_state", "message_id": "exec-T9",
                                             "state": "SUBMITTED", "repo": "o/r", "t": 1000.0})
        report = self.mon.sweep(self.executor, total_budget=10)
        self.assertEqual(report["tasks"][0]["action"], "reconcile")
        self.assertNotIn("poll", report["tasks"][0])


class CliMonitorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runner = run_module.Runner(self.tmp.name)
        self.gh = FakeGitHub()
        self.runner.executor_api = GitHubApi(self.gh.runner)
        self.now = [1000.0]
        self.runner.executor_clock = lambda: self.now[0]
        os.makedirs(self.runner.state_dir, exist_ok=True)

    def tearDown(self):
        self.tmp.cleanup()

    def config(self, enabled=True):
        cfg = {"enabled": True, "executors": {"kiro_web_github": {"enabled": enabled, "poc_repos": ["o/r"]}}}
        Path(self.runner.state_dir, "executors.json").write_text(json.dumps(cfg), encoding="utf-8")

    def test_disabled_by_default(self):
        self.assertEqual(executor_dispatch.monitor(self.runner, "kiro_web_github", 5)[1]["reason"],
                         "executor_disabled")
        self.config(enabled=False)
        self.assertEqual(executor_dispatch.monitor(self.runner, "kiro_web_github", 5)[1]["reason"],
                         "executor_disabled")

    def test_monitor_reports_stalled_task_without_acting(self):
        self.config()
        ledger = os.path.join(self.runner.state_dir, "executors", "kiro_web_github.jsonl")
        os.makedirs(os.path.dirname(ledger), exist_ok=True)
        ex = KiroGitHubExecutor(ledger, authorizer=lambda s: True, api=GitHubApi(self.gh.runner),
                                clock=lambda: self.now[0])
        ex.submit(spec())
        self.now[0] += 5000
        before = [c for c in self.gh.log if c[0] != "GET"]
        code, report = executor_dispatch.monitor(self.runner, "kiro_web_github", 10)
        self.assertEqual(code, 0)
        task = report["tasks"][0]
        self.assertEqual((task["task"], task["poll"], task["stalled"]), ("T1", "ok", True))
        self.assertEqual([c for c in self.gh.log if c[0] != "GET"], before)

    def test_no_tasks_is_not_an_error(self):
        self.config()
        self.assertEqual(executor_dispatch.monitor(self.runner, "kiro_web_github", 5)[0], 0)

    def test_cli_command_exists(self):
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            code = run_module.main(["--skill-root", self.tmp.name, "executor-monitor",
                                    "--executor", "kiro_web_github", "--budget", "1"])
        self.assertEqual(code, 1)  # disabled -> refused, exit 1


if __name__ == "__main__":
    unittest.main()
