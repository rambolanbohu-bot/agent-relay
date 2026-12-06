"""RC15 operator CLI: run read-only diagnostics once and print/write evidence.

Isolated from the relay: it does not import orchestrator/, transport/ or
approvals/, never writes relay state, and a failure here exits non-zero
without touching ChatGPT/Muse traffic.

Exit codes: 0 evidence produced, 2 MCP unavailable, 3 evidence refused.
"""
import argparse
import json
import re
import sys
from pathlib import Path

from devtools_diagnostics import ENVIRONMENTS, EvidenceLeak, collect
from devtools_evidence import EvidenceWriteError, write_evidence
from devtools_session import DevToolsSession, DevToolsUnavailable

EXT_ID_RE = re.compile(r"^[a-p]{32}$")


def run(args, session_factory=DevToolsSession, out=sys.stdout):
    if not EXT_ID_RE.match(args.extension_id):
        print(json.dumps({"status": "fail", "reason": "bad_extension_id"}), file=out)
        return 2
    session = None
    try:
        kwargs = {"extra_flags": tuple(args.extra_flag)}
        if getattr(args, "dedicated_profile", None):
            kwargs["dedicated_profile"] = str(args.dedicated_profile)
            kwargs["headless"] = not getattr(args, "headed", False)
        session = session_factory(str(args.node), str(args.entry), **kwargs)
        session.start()
        report = collect(session, args.extension_id, args.environment,
                         settle_seconds=getattr(args, "settle_seconds", 0) or 0)
    except DevToolsUnavailable as error:
        print(json.dumps({"status": "unavailable", "reason": error.reason,
                          "authority": "none"}), file=out)
        return 2
    except EvidenceLeak:
        print(json.dumps({"status": "refused", "reason": "evidence_leak"}), file=out)
        return 3
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:
                pass
    if args.out_dir:
        try:
            path = write_evidence(report, args.out_dir)
        except EvidenceWriteError as error:
            print(json.dumps({"status": "refused", "reason": str(error)}), file=out)
            return 3
        print(json.dumps({"status": "written", "file": Path(path).name}), file=out)
    else:
        print(json.dumps(report, sort_keys=True), file=out)
    return 0


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--node", required=True, type=Path)
    parser.add_argument("--entry", required=True, type=Path)
    parser.add_argument("--extension-id", required=True)
    parser.add_argument("--environment", required=True, choices=sorted(ENVIRONMENTS))
    parser.add_argument("--out-dir", default=None)
    parser.add_argument("--extra-flag", action="append", default=[])
    parser.add_argument("--dedicated-profile", default=None,
                        help="reuse a disposable profile made by devtools_profile.py "
                             "(test accounts only); default is a temporary isolated profile")
    parser.add_argument("--headed", action="store_true",
                        help="show Chrome; only allowed with --dedicated-profile")
    parser.add_argument("--settle-seconds", type=float, default=0,
                        help="bounded wait (max 120) for the browser this run launched to list "
                             "the extension service worker before checks run; 0 = single sample")
    return parser


def main(argv=None):
    return run(build_parser().parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
