"""RC15 generic Executor Adapter interface (experimental, not wired to run.py).

An executor is a *development executor*: it receives one approved task spec
and returns a branch/PR. It is never a chat participant. The relay core
(orchestrator/, transport/, approvals/) does not import this package.

Submission follows the RC14 send transaction, reusing orchestrator/file_log:
    authorizer(spec) -> send_intent -> backend.submit -> send_confirm
and an unverifiable outcome becomes UNCERTAIN (never an automatic resubmit).
"""
import hashlib
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "orchestrator"))
import file_log  # noqa: E402  (reused RC14 ledger)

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

# Task states. UNCERTAIN means "may have been submitted; do not resubmit".
STATES = ("PREPARED", "SUBMITTED", "RUNNING", "NEEDS_ATTENTION_SUSPECTED",
          "PR_OPEN", "COMPLETED", "FAILED", "UNCERTAIN")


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
        self.task_id, self.repo, self.title = task_id, repo, title.strip()
        self.spec_text, self.project_id = spec_text, project_id
        self.spec_sha256 = hashlib.sha256(spec_text.encode("utf-8")).hexdigest()

    @property
    def message_id(self):
        return "exec-" + self.task_id

    @property
    def nonce(self):
        return "exec-%s-%s" % (self.task_id, self.spec_sha256[:12])


class Executor:
    """Template: subclasses implement _submit/_status/_collect/_find_existing."""

    name = "abstract"

    def __init__(self, ledger_path, authorizer=None):
        self.ledger_path = ledger_path
        self._authorizer = authorizer  # default deny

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

    # -- shared transaction ---------------------------------------------
    def submit(self, spec):
        if self._authorizer is None or not self._authorizer(spec):
            raise NotAuthorized("not_authorized")
        try:
            file_log.send_intent(self.ledger_path, spec.project_id, spec.message_id,
                                 spec.nonce, content_hash=spec.spec_sha256,
                                 content_len=len(spec.spec_text))
        except ValueError:
            # Same task already has an intent: never submit twice.
            raise ExecutorError("duplicate_submission") from None
        try:
            handle = self._submit(spec)
        except ExecutorError as error:
            if getattr(error, "definitely_not_sent", False):
                file_log.send_confirm(self.ledger_path, spec.message_id, "failed")
                raise
            file_log.mark_uncertain(self.ledger_path, spec.message_id, error.reason)
            raise
        except Exception:
            file_log.mark_uncertain(self.ledger_path, spec.message_id, "unexpected_error")
            raise ExecutorError("unexpected_error") from None
        file_log.send_confirm(self.ledger_path, spec.message_id, "sent")
        file_log.append_record(self.ledger_path, {
            "kind": "executor_handle", "message_id": spec.message_id,
            "executor": self.name, "handle": handle})
        return handle

    def reconcile(self, spec):
        """Resolve an UNCERTAIN submission by looking for proof it exists.
        Returns "sent" or "unknown". Never submits."""
        if spec.message_id in file_log.pending_intents(self.ledger_path):
            # Process died between intent and outcome: outcome is unknown.
            file_log.mark_uncertain(self.ledger_path, spec.message_id,
                                    "crash_between_intent_and_outcome")
        if spec.message_id not in {r.get("message_id") for r in
                                   file_log.list_uncertain(self.ledger_path)}:
            return "not_uncertain"
        handle = self._find_existing(spec)
        if handle is None:
            return "unknown"
        file_log.send_reconciled(self.ledger_path, spec.message_id, "sent",
                                 reason="found_by_marker", evidence={"handle": handle})
        return "sent"

    def status(self, handle):
        return self._status(handle)

    def collect(self, handle):
        return self._collect(handle)
