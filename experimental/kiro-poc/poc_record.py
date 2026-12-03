"""Record and finalise real Kiro Web PoC results (operator tool).

This tool never runs Kiro. It only stores what an operator observed and
refuses to produce a verifying evidence file unless every required check was
explicitly recorded as passed. Nothing is inferred or defaulted to passed.

    python poc_record.py --file poc-draft.json set label_trigger pass "issue labelled, branch created"
    python poc_record.py --file poc-draft.json set comment_trigger fail "script comment ignored"
    python poc_record.py --file poc-draft.json status
    python poc_record.py --file poc-draft.json verify-protection --repo owner/poc-repo
    python poc_record.py --file poc-draft.json finalize --out docs/poc/kiro-web-poc.json

The 12th check, branch_protection_enforced, cannot be typed in: only
verify-protection records it, from a live read-only GitHub check bound to the
PoC repository and its default branch. finalize refuses unless that evidence
is VERIFIED, bound, and at most 24 hours old. 11-check (v1) drafts are refused.
"""
import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "executors"))
import policy  # noqa: E402
from executor_base import SECRET_RES  # noqa: E402

CHECKS = policy.REQUIRED_POC_CHECKS
MAX_PROTECTION_AGE = timedelta(hours=24)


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
    if name == policy.PROTECTION_CHECK:
        raise ValueError("machine_verified_check_use_verify-protection")
    if result not in ("pass", "fail"):
        raise ValueError("result_must_be_pass_or_fail")
    if not note or len(note) > 160 or any(rx.search(note) for rx in SECRET_RES):
        raise ValueError("bad_note")
    data["checks"][name] = {"passed": result == "pass", "evidence": note}
    return data


def record_protection(data, result):
    """Store a protection.verify_branch_protection() result as the 12th check."""
    repo = result.get("repo")
    if data.get("poc_repo") not in (None, repo):
        raise ValueError("repo_differs_from_draft_poc_repo")
    data["poc_repo"] = repo
    data["checks"][policy.PROTECTION_CHECK] = {
        "passed": result.get("status") == "VERIFIED",
        "evidence": "machine: %s (%s)" % (result.get("status"), result.get("reason")),
        "machine_evidence": {k: result.get(k) for k in
                             ("status", "method", "repo", "branch", "observed_at", "reason", "facts")}}
    return data


def missing(data):
    return [c for c in CHECKS if c not in data.get("checks", {})]


def now():
    return datetime.now(timezone.utc)


def finalize(data):
    """Return (evidence_bytes, sha256). Raises if any check is missing or failed."""
    if data.get("schema") in policy.LEGACY_POC_SCHEMAS:
        raise ValueError("legacy_draft_not_upgraded")
    if data.get("schema") != policy.POC_SCHEMA:
        raise ValueError("unknown_schema")
    gaps = missing(data)
    if gaps:
        raise ValueError("unrecorded_checks:" + ",".join(gaps))
    failed = [c for c in CHECKS if data["checks"][c]["passed"] is not True]
    if failed:
        raise ValueError("failed_checks:" + ",".join(failed))
    check = data["checks"][policy.PROTECTION_CHECK]
    if not policy.protection_evidence_ok(check, data.get("poc_repo")):
        raise ValueError("branch_protection_evidence_invalid")
    try:
        observed = datetime.fromisoformat(check["machine_evidence"]["observed_at"])
    except (TypeError, ValueError):
        raise ValueError("branch_protection_evidence_invalid") from None
    if observed.tzinfo is None or now() - observed > MAX_PROTECTION_AGE:
        raise ValueError("branch_protection_evidence_stale")
    raw = (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8")
    return raw, hashlib.sha256(raw).hexdigest()


_api = None  # tests inject a fake GitHubApi here


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--file", required=True)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("set")
    p.add_argument("check")
    p.add_argument("result")
    p.add_argument("note")
    sub.add_parser("status")
    p = sub.add_parser("verify-protection")
    p.add_argument("--repo", required=True)
    p = sub.add_parser("finalize")
    p.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    data = load(args.file)
    try:
        if args.cmd == "set":
            save(args.file, set_check(data, args.check, args.result, args.note))
            print(json.dumps({"recorded": args.check, "unrecorded": missing(data)}))
        elif args.cmd == "verify-protection":
            import protection
            from kiro_github import GitHubApi
            result = protection.verify_branch_protection(_api or GitHubApi(), args.repo)
            save(args.file, record_protection(data, result))
            print(json.dumps({"branch_protection_enforced": result["status"], "reason": result["reason"],
                              "repo": result["repo"], "branch": result["branch"],
                              "observed_at": result["observed_at"], "facts": result["facts"]}))
            return 0 if result["status"] == "VERIFIED" else 1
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
