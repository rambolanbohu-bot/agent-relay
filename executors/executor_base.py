"""Generic Executor Adapter interface for Agent Relay (RC15).

An executor is a *development executor*: it receives one approved task spec
and returns a branch/PR. It is never a chat participant and never replaces
the ChatGPT/Muse relay. Everything here is disabled by default (see
registry.py / policy.py) and is only reachable from orchestrator/run.py
through the Human Approval Gate.

Submission follows the RC14 send transaction, reusing orchestrator/file_log:
    policy checks -> authorizer(spec) -> send_intent -> backend.submit
    -> send_confirm | send_failed | send_uncertain
An unverifiable outcome is UNCERTAIN and is never resubmitted automatically.
Task lifecycle states are appended to the same ledger as ``executor_state``.
"""
import hashlib
import os
import re
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "orchestrator"))
import file_log  # noqa: E402  (reused RC14 ledger)
from locking import FileLock, lock_path_for  # noqa: E402

TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}/[A-Za-z0-9._-]{1,100}$")
MAX_SPEC_CHARS = 8000  # same cap as the relay message limit
SECRET_RES = (
    re.compile(r"(?i)\b(token|secret|password|passwd|api[_-]?key|authorization)\b\s*[:=]\s*\S+"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=\-]{8,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)
# A spec must not be able to (re)trigger the executor by itself: a "/kiro"
# command or a request to apply the trigger label would start a second task
# or a feedback loop on the remote side.
TRIGGER_RE = re.compile(r"(?im)(^|\s)/kiro(?![\w])|\blabel(?:s|ed)?\b[^\n]{0,40}\bkiro\b")

TERMINAL_STATES = frozenset(("COMPLETED", "FAILED"))
TRANSITIONS = {
    "PREPARED": {"SUBMITTED", "FAILED", "UNCERTAIN"},
    "SUBMITTED": {"RUNNING", "NEEDS_ATTENTION_SUSPECTED", "PR_OPEN", "COMPLETED", "FAILED"},
    "RUNNING": {"NEEDS_ATTENTION_SUSPECTED", "PR_OPEN", "COMPLETED", "FAILED"},
    "NEEDS_ATTENTION_SUSPECTED": {"RUNNING", "PR_OPEN", "COMPLETED", "FAILED"},
    "PR_OPEN": {"COMPLETED", "FAILED"},
    "UNCERTAIN": {"SUBMITTED", "FAILED"},
    "COMPLETED": set(), "FAILED": set(),
}
STATES = tuple(TRANSITIONS)


class ExecutorError(Exception):
    """Carries a fixed reason identifier only."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class NotAuthorized(ExecutorError):
    pass


class TaskSpec:
    """Immutable approved task. The hash is what approval binds to."""

    def __init__(self, task_id, repo, title, spec_text, project_id="P-UNSET"):
        if not TASK_ID_RE.match(task_id or ""):
            raise ExecutorError("bad_task_id")
        if not REPO_RE.match(repo or ""):
            raise ExecutorError("bad_repo")
        if not isinstance(spec_text, str) or not spec_text.strip():
            raise ExecutorError("empty_spec")
        if len(spec_text) > MAX_SPEC_CHARS:
            raise ExecutorError("spec_too_long")
        if not isinstance(title, str) or not title.strip() or len(title) > 120 \
                or "\n" in title:
            raise ExecutorError("bad_title")
        if any(rx.search(spec_text) or rx.search(title) for rx in SECRET_RES):
            raise ExecutorError("spec_contains_credential")
        if TRIGGER_RE.search(spec_text) or TRIGGER_RE.search(title):
            raise ExecutorError("spec_contains_trigger")
        self.task_id, self.repo, self.title = task_id, repo, title.strip()
        self.spec_text, self.project_id = spec_text, project_id
        self.spec_sha256 = hashlib.sha256(spec_text.encode("utf-8")).hexdigest()

    @property
    def message_id(self):
        return "exec-" + self.task_id

    @property
    def nonce(self):
        return "exec-%s-%s" % (self.task_id, self.spec_sha256[:12])


# -- ledger helpers (lifecycle) ----------------------------------------------
def ledger_records(ledger_path, timeout=5):
    """Read the ledger under the same lock writers use, so a reader never sees a
    half-written line. Unreadable or corrupt ledger fails CLOSED: callers refuse
    to act rather than guess (an unknown ledger could hide an open task)."""
    if not os.path.exists(ledger_path):
        return []
    try:
        with FileLock(lock_path_for(ledger_path), timeout=timeout):
            return file_log.read_records(ledger_path)
    except TimeoutError:
        raise ExecutorError("ledger_busy") from None
    except (ValueError, OSError):
        raise ExecutorError("ledger_corrupt") from None


def task_states(ledger_path):
    """message_id -> latest recorded lifecycle state."""
    states = {}
    for rec in ledger_records(ledger_path):
        if rec.get("kind") == "executor_state":
            states[rec["message_id"]] = rec["state"]
    return states


def open_tasks(ledger_path, repo):
    """message_ids on ``repo`` that are not in a terminal state. UNCERTAIN
    counts as open (it may exist remotely). An intent whose state record was
    never written (crash) is counted for every repo, conservatively."""
    latest = {}
    for rec in ledger_records(ledger_path):
        if rec.get("kind") == "executor_state":
            latest[rec["message_id"]] = (rec["state"], rec.get("repo"))
    out = [m for m, (state, r) in latest.items()
           if r == repo and state not in TERMINAL_STATES]
    for mid in file_log.pending_intents(ledger_path):
        if mid not in latest and mid not in out:
            out.append(mid)
    return out


class Executor:
    """Template: subclasses implement _submit/_status/_collect/_find_existing."""

    name = "abstract"

    def __init__(self, ledger_path, authorizer=None, audit=None, max_open_per_repo=1,
                 clock=time.time):
        self._base_clock = clock
        self.ledger_path = ledger_path
        self._authorizer = authorizer  # default deny
        self._audit = audit or (lambda event, **fields: None)
        self.max_open_per_repo = max_open_per_repo

    # -- required of backends -------------------------------------------
    def _submit(self, spec):
        raise NotImplementedError

    def _status(self, handle):
        raise NotImplementedError

    def _collect(self, handle):
        raise NotImplementedError

    def _find_existing(self, spec):
        """Return a handle if the task demonstrably exists, else None."""
        raise NotImplementedError

    def scope(self, trigger=None):
        """The operation scope an approver sees and approves."""
        raise NotImplementedError

    def mark_write_attempt(self, spec):
        """Record, durably and before the first remote write, that a write is about to be tried.
        If the marker cannot be stored the write is not attempted (provably not sent)."""
        try:
            file_log.append_record(self.ledger_path, {
                "kind": "executor_write_attempt", "message_id": spec.message_id,
                "executor": self.name, "t": self._base_clock()})
        except Exception:
            error = ExecutorError("ledger_unwritable")
            error.definitely_not_sent = True
            raise error from None

    def _repo_of(self, message_id):
        for rec in reversed(ledger_records(self.ledger_path)):
            if rec.get("kind") == "executor_state" and rec.get("message_id") == message_id:
                return rec.get("repo")
        return None

    # -- lifecycle ---------------------------------------------------------
    def _set_state(self, message_id, state, detail="", repo=None):
        current = task_states(self.ledger_path).get(message_id)
        if current == state:
            return False
        if current is not None and state not in TRANSITIONS.get(current, ()):
            self._audit("state_transition_ignored", message_id=message_id,
                        from_state=current, to_state=state)
            return False
        file_log.append_record(self.ledger_path, {
            "kind": "executor_state", "message_id": message_id, "state": state,
            "repo": repo or self._repo_of(message_id), "detail": str(detail)[:80],
            "t": self._base_clock()})
        self._audit("state", message_id=message_id, state=state)
        return True

    def _reserve(self, spec):
        # 1. local policy first, so a refusal never consumes an approval
        if len(open_tasks(self.ledger_path, spec.repo)) >= self.max_open_per_repo:
            self._audit("submit_refused", task_id=spec.task_id, reason="open_task_limit")
            raise ExecutorError("open_task_limit")
        # 2. approval (one-time; consumed only when it returns True)
        if self._authorizer is None or not self._authorizer(spec):
            self._audit("submit_refused", task_id=spec.task_id, reason="not_authorized")
            raise NotAuthorized("not_authorized")
        # 3. durable intent BEFORE any remote effect
        try:
            file_log.send_intent(self.ledger_path, spec.project_id, spec.message_id,
                                 spec.nonce, content_hash=spec.spec_sha256,
                                 content_len=len(spec.spec_text))
        except ValueError:
            self._audit("submit_refused", task_id=spec.task_id, reason="duplicate_submission")
            raise ExecutorError("duplicate_submission") from None

    # -- shared transaction ---------------------------------------------
    def submit(self, spec):
        # One critical section for "is there room?" + approval + intent. Without
        # it two concurrent submissions could both pass the open-task check.
        # The lock is released before any network call.
        os.makedirs(os.path.dirname(os.path.abspath(self.ledger_path)), exist_ok=True)
        try:
            with FileLock(self.ledger_path + ".submit.lock", timeout=10):
                self._reserve(spec)
        except TimeoutError:
            self._audit("submit_refused", task_id=spec.task_id, reason="submit_busy")
            raise ExecutorError("submit_busy") from None
        self._set_state(spec.message_id, "PREPARED", repo=spec.repo)
        try:
            handle = self._submit(spec)
        except ExecutorError as error:
            if getattr(error, "definitely_not_sent", False):
                file_log.send_confirm(self.ledger_path, spec.message_id, "failed")
                self._set_state(spec.message_id, "FAILED", error.reason)
                self._audit("submit_failed", task_id=spec.task_id, reason=error.reason)
                raise
            file_log.mark_uncertain(self.ledger_path, spec.message_id, error.reason)
            self._set_state(spec.message_id, "UNCERTAIN", error.reason)
            self._audit("submit_uncertain", task_id=spec.task_id, reason=error.reason)
            raise
        except Exception:
            file_log.mark_uncertain(self.ledger_path, spec.message_id, "unexpected_error")
            self._set_state(spec.message_id, "UNCERTAIN", "unexpected_error")
            self._audit("submit_uncertain", task_id=spec.task_id, reason="unexpected_error")
            raise ExecutorError("unexpected_error") from None
        file_log.send_confirm(self.ledger_path, spec.message_id, "sent")
        file_log.append_record(self.ledger_path, {
            "kind": "executor_handle", "message_id": spec.message_id,
            "executor": self.name, "handle": handle})
        self._set_state(spec.message_id, "SUBMITTED")
        self._audit("submitted", task_id=spec.task_id)
        return handle

    def reconcile(self, spec):
        """Resolve an UNCERTAIN submission by looking for proof it exists.
        Returns "sent" or "unknown". Never submits."""
        if spec.message_id in file_log.pending_intents(self.ledger_path):
            # Process died between intent and outcome: outcome is unknown.
            file_log.mark_uncertain(self.ledger_path, spec.message_id,
                                    "crash_between_intent_and_outcome")
            self._set_state(spec.message_id, "UNCERTAIN", "crash")
        if spec.message_id not in {r.get("message_id") for r in
                                   file_log.list_uncertain(self.ledger_path)}:
            return "not_uncertain"
        handle = self._find_existing(spec)
        if handle is None:
            self._audit("reconcile_unknown", task_id=spec.task_id)
            return "unknown"
        file_log.send_reconciled(self.ledger_path, spec.message_id, "sent",
                                 reason="found_by_marker", evidence={"handle": handle})
        file_log.append_record(self.ledger_path, {
            "kind": "executor_handle", "message_id": spec.message_id,
            "executor": self.name, "handle": handle})
        self._set_state(spec.message_id, "SUBMITTED", "reconciled")
        self._audit("reconciled", task_id=spec.task_id)
        return "sent"

    def status(self, handle, message_id=None):
        result = self._status(handle)
        if message_id and result.get("state") in STATES:
            self._set_state(message_id, result["state"], repo=handle.get("repo"))
        return result

    def collect(self, handle, message_id=None):
        return self._collect(handle)
