"""Record and finalise real Kiro Web PoC results (operator tool).

This tool never runs Kiro. It only stores what an operator observed and
refuses to produce a verifying evidence file unless every required check was
explicitly recorded as passed. Nothing is inferred or defaulted to passed.

    python poc_record.py --file poc-draft.json set label_trigger pass "issue labelled, branch created"
    python poc_record.py --file poc-draft.json set comment_trigger fail "script comment ignored"
    python poc_record.py --file poc-draft.json status
    python poc_record.py --file poc-draft.json finalize --out docs/poc/kiro-web-poc.json
"""
import argparse
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "executors"))
import policy  # noqa: E402
from executor_base import SECRET_RES  # noqa: E402

CHECKS = policy.REQUIRED_POC_CHECKS


def load(path):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    return {"schema": policy.POC_SCHEMA, "executor": "kiro_web_github", "environment": "live_kiro_web",
            "repo_class": "disposable_private", "checks": {}}


def save(path, data):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, indent=2, sort_keys=True)


def set_check(data, name, result, note):
    if name not in CHECKS:
        raise ValueError("unknown_check")
    if result not in ("pass", "fail"):
        raise ValueError("result_must_be_pass_or_fail")
    if not note or len(note) > 160 or any(rx.search(note) for rx in SECRET_RES):
        raise ValueError("bad_note")
    data["checks"][name] = {"passed": result == "pass", "evidence": note}
    return data


def missing(data):
    return [c for c in CHECKS if c not in data.get("checks", {})]


def finalize(data):
    """Return (evidence_bytes, sha256). Raises if any check is missing or failed."""
    gaps = missing(data)
    if gaps:
        raise ValueError("unrecorded_checks:" + ",".join(gaps))
    failed = [c for c in CHECKS if data["checks"][c]["passed"] is not True]
    if failed:
        raise ValueError("failed_checks:" + ",".join(failed))
    raw = (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8")
    return raw, hashlib.sha256(raw).hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--file", required=True)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("set")
    p.add_argument("check")
    p.add_argument("result")
    p.add_argument("note")
    sub.add_parser("status")
    p = sub.add_parser("finalize")
    p.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    data = load(args.file)
    try:
        if args.cmd == "set":
            save(args.file, set_check(data, args.check, args.result, args.note))
            print(json.dumps({"recorded": args.check, "unrecorded": missing(data)}))
        elif args.cmd == "status":
            print(json.dumps({"recorded": sorted(data.get("checks", {})), "unrecorded": missing(data),
                              "failed": [c for c, v in data.get("checks", {}).items() if not v["passed"]]}))
        else:
            raw, sha = finalize(data)
            with open(args.out, "xb") as handle:
                handle.write(raw)
            print(json.dumps({"written": args.out, "poc_evidence_sha256": sha}))
    except (ValueError, OSError) as error:
        print(json.dumps({"refused": str(error)}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
