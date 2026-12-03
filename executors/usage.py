"""Credit / usage accounting for executors (RC15).

No executor in this release reports usage through an API (Kiro Web exposes
credits in its UI; no programmatic source was found in the official docs).
Entries therefore carry an explicit ``source``: "manual_observation" (an
operator read the number) or "executor_report" (reserved for a future
verified API). Nothing is ever estimated or invented.

Budget guard (fail closed): when a budget is configured, a new task is
refused while any finished task has no recorded usage, or once the recorded
total reaches the budget.
"""
import math
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "orchestrator"))
import file_log  # noqa: E402

from executor_base import (ExecutorError, SECRET_RES, TERMINAL_STATES, ledger_records,  # noqa: E402
                           task_states)

SOURCES = ("manual_observation", "executor_report")
UNITS = ("credits",)


class UsageLedger:
    def __init__(self, path):
        self.path = path

    def record(self, executor, task_id, amount, source="manual_observation",
               unit="credits", note=""):
        if source not in SOURCES or unit not in UNITS:
            raise ExecutorError("bad_usage_source_or_unit")
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) \
                or not math.isfinite(amount) or amount < 0:
            raise ExecutorError("bad_usage_amount")
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$", task_id or ""):
            raise ExecutorError("bad_task_id")
        if len(note) > 80 or any(rx.search(note) for rx in SECRET_RES):
            raise ExecutorError("bad_usage_note")
        file_log.append_record(self.path, {
            "kind": "executor_usage", "executor": executor, "task_id": task_id,
            "amount": amount, "unit": unit, "source": source, "note": note})

    def entries(self, executor=None):
        return [r for r in ledger_records(self.path)
                if r.get("kind") == "executor_usage"
                and (executor is None or r.get("executor") == executor)]

    def total(self, executor=None):
        return sum(r["amount"] for r in self.entries(executor))

    def unaccounted(self, ledger_path, executor=None):
        """Task ids that reached a terminal state with no usage entry."""
        accounted = {r["task_id"] for r in self.entries(executor)}
        out = []
        for message_id, state in task_states(ledger_path).items():
            task_id = message_id[len("exec-"):]
            if state in TERMINAL_STATES and task_id not in accounted:
                out.append(task_id)
        return sorted(out)

    def budget_ok(self, ledger_path, executor, budget):
        """(ok, reason). ``budget`` None means no budget configured."""
        if budget is None:
            return True, "no_budget"
        if self.unaccounted(ledger_path, executor):
            return False, "usage_unaccounted"
        if self.total(executor) >= budget:
            return False, "budget_exhausted"
        return True, "within_budget"
