"""Append-only audit log for executor operations (RC15).

Reuses the RC14 file_log writer (locked, fsynced, sequence numbered). Only
short identifiers, reason codes, booleans and numbers are stored: never spec
text, tokens, URLs or API responses.
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "orchestrator"))
import file_log  # noqa: E402

from executor_base import SECRET_RES  # noqa: E402

URL_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9+.\-]*://\S+")
MAX_VALUE = 80


def _clean(value):
    if isinstance(value, bool) or isinstance(value, (int, float)) or value is None:
        return value
    text = str(value)
    if len(text) > MAX_VALUE or URL_RE.search(text) or any(rx.search(text) for rx in SECRET_RES):
        return "<redacted>"
    return text


class AuditLog:
    def __init__(self, path):
        self.path = path

    def __call__(self, event, **fields):
        record = {"kind": "executor_audit", "event": _clean(event)}
        for key, value in fields.items():
            record[str(key)[:40]] = _clean(value)
        try:
            file_log.append_record(self.path, record)
        except Exception:
            # Auditing is best effort for control flow: a broken audit file must
            # not abort a submission between its intent and its outcome.
            self.failures += 1

    failures = 0

    def events(self):
        return [r for r in file_log.read_records(self.path) if r.get("kind") == "executor_audit"]
