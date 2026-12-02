"""Write redacted RC15 evidence bundles. Refuses anything that leaks."""
import hashlib
import json
import os
from datetime import datetime, timezone

from devtools_redact import find_leaks


class EvidenceWriteError(Exception):
    pass


def write_evidence(report, directory, now=None):
    """Write ``report`` as canonical JSON named by its SHA-256 prefix.

    The directory must already exist and be operator-chosen. Existing files
    are never overwritten. Returns the file path.
    """
    if find_leaks(report):
        raise EvidenceWriteError("evidence_leak")
    if report.get("authority") != "none" or report.get("scope") != "observe_only":
        raise EvidenceWriteError("evidence_must_be_observe_only")
    if not os.path.isdir(directory):
        raise EvidenceWriteError("directory_missing")
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    body = json.dumps(report, sort_keys=True, indent=2, ensure_ascii=True) + "\n"
    digest = hashlib.sha256(body.encode("ascii")).hexdigest()
    name = "rc15-evidence-%s-%s-%s.json" % (report.get("environment", "unknown"),
                                             stamp, digest[:12])
    path = os.path.join(directory, name)
    try:
        with open(path, "x", encoding="ascii", newline="\n") as handle:
            handle.write(body)
    except FileExistsError:
        raise EvidenceWriteError("file_exists") from None
    except OSError:
        raise EvidenceWriteError("write_failed") from None
    return path
