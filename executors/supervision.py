"""Task heartbeat, timeout detection, bounded non-blocking polling and resume (RC15).

Design rules:
  * Everything is derived from the append-only ledger, so a crashed or
    interrupted sweep resumes by simply running again. There is no in-memory
    state to lose and no loop: one call does one bounded pass and returns.
  * A status query never blocks the caller longer than ``poll_budget`` seconds
    (it runs in a worker thread; the underlying gh call has its own timeout).
  * Nothing here can submit, resubmit, close, merge or cancel. A stalled or
    timed-out task is REPORTED (``operator_review``); it stays open, so the
    per-repo open-task limit keeps blocking a second dispatch while the first
    may still be running remotely.
  * Failures become recorded poll failures, never exceptions.
"""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "orchestrator"))
import file_log  # noqa: E402

from executor_base import ExecutorError, TERMINAL_STATES, ledger_records  # noqa: E402

HEARTBEAT = "executor_heartbeat"
POLL_FAILURE = "executor_poll_failure"


class TaskMonitor:
    def __init__(self, ledger_path, clock=time.time, stale_after=900, task_timeout=21600,
                 max_poll_failures=3, poll_budget=20, audit=None, max_abandoned_workers=2):
        self.ledger_path = ledger_path
        self._clock = clock
        self.stale_after, self.task_timeout = stale_after, task_timeout
        self.max_poll_failures, self.poll_budget = max_poll_failures, poll_budget
        self._audit = audit or (lambda event, **fields: None)
        self.last_worker = None
        # Workers whose call outlived poll_budget. Bounded so repeated timeouts
        # cannot pile up threads (each blocked gh call also dies on its own 30 s limit).
        self.max_abandoned_workers = max_abandoned_workers
        self._abandoned = []

    # -- writes (ledger only) ---------------------------------------------------
    def heartbeat(self, message_id, phase):
        file_log.append_record(self.ledger_path, {
            "kind": HEARTBEAT, "message_id": message_id, "phase": str(phase)[:40],
            "t": self._clock()})

    def _record_failure(self, message_id, reason):
        file_log.append_record(self.ledger_path, {
            "kind": POLL_FAILURE, "message_id": message_id, "reason": str(reason)[:40],
            "t": self._clock()})
        self._audit("poll_failure", message_id=message_id, reason=reason)

    # -- reads (no network, no blocking) -------------------------------------------
    def tasks(self):
        """message_id -> derived facts, from the ledger only."""
        info = {}
        for rec in ledger_records(self.ledger_path):
            mid, kind = rec.get("message_id"), rec.get("kind")
            if not mid:
                continue
            t = info.setdefault(mid, {"state": None, "repo": None, "handle": None, "first_t": None,
                                      "last_activity": None, "last_poll_ok": None,
                                      "consecutive_poll_failures": 0, "pending_intent": False})
            if kind == "send_intent":
                t["pending_intent"] = True
            elif kind in ("send_success", "send_failed", "send_uncertain"):
                t["pending_intent"] = False
            elif kind == "executor_state":
                t["state"], t["repo"] = rec["state"], rec.get("repo") or t["repo"]
                t["first_t"] = t["first_t"] if t["first_t"] is not None else rec.get("t")
                t["last_activity"] = rec.get("t", t["last_activity"])
            elif kind == "executor_handle":
                t["handle"] = rec.get("handle")
            elif kind == HEARTBEAT:
                t["last_activity"] = rec.get("t", t["last_activity"])
                if rec.get("phase") == "poll_ok":
                    t["last_poll_ok"] = rec.get("t")
                    t["consecutive_poll_failures"] = 0
            elif kind == POLL_FAILURE:
                t["consecutive_poll_failures"] += 1
        return info

    def assess(self, message_id, facts=None, now=None):
        """What should happen next. Pure function of the ledger and the clock."""
        facts = facts or self.tasks().get(message_id)
        now = self._clock() if now is None else now
        if facts is None:
            return {"action": "unknown_task"}
        out = {"state": facts["state"], "repo": facts["repo"], "stalled": False,
               "deadline_exceeded": False}
        if facts["state"] in TERMINAL_STATES:
            return dict(out, action="none")
        if facts["state"] == "UNCERTAIN" or (facts["state"] is None and facts["pending_intent"]):
            return dict(out, action="reconcile")
        if facts["first_t"] is not None and now - facts["first_t"] > self.task_timeout:
            out["deadline_exceeded"] = True
        last = facts["last_activity"] if facts["last_activity"] is not None else facts["first_t"]
        if last is not None and now - last > self.stale_after:
            out["stalled"] = True
        if out["deadline_exceeded"]:
            return dict(out, action="operator_review")
        if facts["consecutive_poll_failures"] >= self.max_poll_failures:
            return dict(out, action="check_connectivity")
        return dict(out, action="poll")

    # -- one bounded status query -----------------------------------------------------
    def abandoned_workers(self):
        self._abandoned = [w for w in self._abandoned if w.is_alive()]
        return len(self._abandoned)

    def poll_once(self, executor, message_id, handle):
        if self.abandoned_workers() >= self.max_abandoned_workers:
            # Do not start more work while earlier calls are still stuck.
            self._record_failure(message_id, "too_many_hung_polls")
            return {"poll": "skipped", "reason": "too_many_hung_polls"}
        box = {}

        def work():
            try:
                box["value"] = executor.status(handle, message_id)
            except ExecutorError as error:
                box["error"] = error.reason
            except Exception:
                box["error"] = "unexpected_error"

        worker = threading.Thread(target=work, daemon=True)
        self.last_worker = worker  # tests join it; a timed-out worker may still finish later
        worker.start()
        worker.join(self.poll_budget)
        if worker.is_alive():
            self._abandoned.append(worker)
            self._record_failure(message_id, "poll_timeout")
            return {"poll": "timeout"}
        if "error" in box:
            self._record_failure(message_id, box["error"])
            return {"poll": "error", "reason": box["error"]}
        self.heartbeat(message_id, "poll_ok")
        return {"poll": "ok", "state": box["value"].get("state")}

    # -- resumable sweep ------------------------------------------------------------------
    def sweep(self, executor, total_budget=60.0):
        """One bounded pass over open tasks, least recently polled first.
        Returns what was done and what remains; call again to continue."""
        started = time.monotonic()
        try:
            facts = self.tasks()
        except ExecutorError as error:  # corrupt/busy ledger: report, do nothing
            return {"tasks": [], "deferred_to_next_pass": [], "error": error.reason,
                    "note": "ledger unreadable; nothing was polled or changed"}
        order = sorted((m for m, f in facts.items() if f["state"] not in TERMINAL_STATES),
                       key=lambda m: (facts[m]["last_poll_ok"] or 0, m))
        report, remaining = [], []
        for mid in order:
            verdict = self.assess(mid, facts[mid])
            entry = {"task": mid[len("exec-"):] if mid.startswith("exec-") else mid, **verdict}
            if verdict["action"] == "poll" and facts[mid]["handle"]:
                if time.monotonic() - started >= total_budget:
                    remaining.append(entry["task"])
                    continue
                entry.update(self.poll_once(executor, mid, facts[mid]["handle"]))
            elif verdict["action"] == "poll":
                entry["action"] = "reconcile"  # open task without a handle: needs reconciliation
            report.append(entry)
        return {"tasks": report, "deferred_to_next_pass": remaining,
                "note": "read-only; nothing was submitted, closed, merged or cancelled"}
