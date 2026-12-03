r"""Windows acceptance harness for RC15 (tasks W0-W10).

Records results as JSON under  <root>\evidence\<date>\W<n>\result.json.
It REFUSES to write a "windows_real_chrome" result anywhere except on Windows,
so a cloud/Linux run can never be mistaken for Windows acceptance. Statuses:
PASS, FAIL, NOT_RUN, BLOCKED (needs something the operator must supply).
Manual steps are recorded with `record`; the overall verdict is NOT_ACCEPTED
unless every task W1-W13 is PASS.

Stdlib only. Run from the repository root, e.g.:
    py -3 experimental\windows-handoff\w_harness.py --root %USERPROFILE%\agent-relay-acceptance env
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "experimental", "rc15-devtools"))
sys.path.insert(0, os.path.join(REPO, "tests"))

from devtools_redact import find_leaks  # noqa: E402

TASKS = tuple("W%d" % n for n in range(1, 14))
STATUSES = ("PASS", "FAIL", "NOT_RUN", "BLOCKED")
PINNED_MCP = "chrome-devtools-mcp@1.15.0"
PINNED_INTEGRITY = "sha512-aTzn91oqq4e/uHE8NJvXF21yGS4svisILdBisKJ1jx1BZEuxRbuZTokCAYe2cD7KimB3MY/PTJH4gkIPMu67Pw=="


class HarnessError(Exception):
    pass


def environment_label(simulate=False):
    if sys.platform == "win32":
        return "windows_real_chrome"
    if simulate:
        return "simulated"
    raise HarnessError("not_windows: refusing to write a windows_real_chrome result on " + sys.platform)


def today():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d")


def task_dir(root, task, date=None):
    if task not in TASKS + ("W0",):
        raise HarnessError("unknown_task")
    path = os.path.join(root, "evidence", date or today(), task)
    os.makedirs(path, exist_ok=True)
    return path


def write_result(root, task, status, checks=None, notes="", simulate=False, date=None):
    if status not in STATUSES:
        raise HarnessError("bad_status")
    label = environment_label(simulate)
    body = {"task": task, "status": status, "environment": label,
            "recorded_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "checks": checks or {}, "notes": str(notes)[:500]}
    leaks = find_leaks({"checks": body["checks"]})
    if leaks:
        raise HarnessError("evidence_leak")
    path = os.path.join(task_dir(root, task, date), "result.json")
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(body, handle, indent=2, sort_keys=True)
    return path


def load_results(root, date=None):
    base = os.path.join(root, "evidence", date or today())
    out = {}
    for task in TASKS:
        path = os.path.join(base, task, "result.json")
        try:
            with open(path, "r", encoding="utf-8") as handle:
                out[task] = json.load(handle)
        except (OSError, ValueError):
            out[task] = None
    return out


def verdict(results):
    """ACCEPTED only when every W1-W13 is a PASS recorded on Windows."""
    rows, accepted = [], True
    for task in TASKS:
        r = results.get(task)
        if r is None:
            status = "NOT_RUN"
        elif r.get("environment") != "windows_real_chrome":
            status = "NOT_WINDOWS"
        else:
            status = r.get("status", "NOT_RUN")
        accepted &= status == "PASS"
        rows.append((task, status))
    return ("ACCEPTED" if accepted else "NOT_ACCEPTED"), rows


def run(cmd, cwd=None, timeout=1800):
    done = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout)
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def parse_unittest_counts(text):
    m = re.search(r"Tests run: (\d+), failures: (\d+), errors: (\d+), skipped: (\d+)", text)
    return {"run": int(m[1]), "failures": int(m[2]), "errors": int(m[3]), "skipped": int(m[4])} if m else None


def evaluate_diagnosis(task, report, expect_host_signal=None):
    """Pure function: turn a diagnostics report into (status, checks)."""
    checks = report.get("checks", {})
    ext = checks.get("extension", {}).get("status")
    sw = checks.get("service_worker", {})
    result = {"extension": ext, "service_worker": sw.get("status"),
              "host_signal": sw.get("host_signal"), "environment_label": report.get("environment")}
    if report.get("environment") != "windows_real_chrome":
        return "FAIL", dict(result, reason="evidence_not_labelled_windows")
    if task == "W3":
        ok = ext == "pass" and sw.get("status") == "pass" and sw.get("worker_listed") is True
    elif task == "W4":
        ok = sw.get("host_signal") == expect_host_signal and expect_host_signal is not None \
            and (expect_host_signal != "native_host_connected" or sw.get("reconnect_attempts", 0) <= 1)
    elif task == "W5":
        sites = {}
        for site in ("chatgpt", "muse"):
            pages = checks.get(site) or []
            sites[site] = [{"composer_count": p.get("dom", {}).get("dom", {}).get("composer_count"),
                            "fallback": p.get("dom", {}).get("selector_fallback_groups")} for p in pages]
        result["sites"] = sites
        ok = all(sites[s] and all((p["composer_count"] or 0) >= 1 for p in sites[s]) for s in sites)
    else:
        ok = False
    return ("PASS" if ok else "FAIL"), result


def cmd_env(args):
    info = {"platform": sys.platform, "python": sys.version.split()[0]}
    for name, cmd in (("node", ["node", "--version"]), ("npm", ["npm", "--version"]),
                      ("git_sha", ["git", "-C", REPO, "rev-parse", "HEAD"]),
                      ("git_branch", ["git", "-C", REPO, "branch", "--show-current"]),
                      ("git_dirty", ["git", "-C", REPO, "status", "--porcelain"])):
        try:
            code, out = run(cmd, timeout=60)
            info[name] = (out.strip() if name != "git_dirty" else bool(out.strip())) if code == 0 else "unavailable"
        except (OSError, subprocess.TimeoutExpired):
            info[name] = "unavailable"
    info["pinned_mcp"] = PINNED_MCP
    status = "PASS" if sys.platform == "win32" and info.get("git_dirty") is False else "FAIL"
    path = write_result(args.root, "W0", status, info, "environment report", args.simulate)
    print(json.dumps({"W0": status, "file": path}))
    return 0 if status == "PASS" else 1


def cmd_w1(args):
    code, out = run([sys.executable, os.path.join(REPO, "tests", "run_tests.py"), "--suite", "core"], REPO)
    counts = parse_unittest_counts(out)
    checks = {"core_suite_exit": code, "counts": counts}
    ok = code == 0 and counts and counts["failures"] == 0 and counts["errors"] == 0
    if args.dist:
        dcode, dout = run([sys.executable, os.path.join(REPO, "tests", "build_dist.py"), "--out",
                           os.path.join(args.root, "dist-%s" % today()), "--verify"], REPO)
        checks["dist_build_and_core_inside_dist_exit"] = dcode
        checks["dist_counts"] = parse_unittest_counts(dout)
        ok = ok and dcode == 0
    print(json.dumps({"W1": "PASS" if ok else "FAIL", "checks": checks}))
    write_result(args.root, "W1", "PASS" if ok else "FAIL", checks, "", args.simulate)
    return 0 if ok else 1


def cmd_diagnose(args):
    cmd = [sys.executable, os.path.join(REPO, "experimental", "rc15-devtools", "devtools_diagnose.py"),
           "--node", args.node, "--entry", args.entry, "--extension-id", args.extension_id,
           "--environment", "windows_real_chrome"]
    if args.profile:
        cmd += ["--dedicated-profile", args.profile]
    if args.headed:
        cmd.append("--headed")
    cmd += ["--extra-flag=--chromeArg=--load-extension=" + args.extension_dir] if args.extension_dir else []
    task_path = task_dir(args.root, args.task)
    code, out = run(cmd, REPO, timeout=300)
    try:
        report = json.loads(out[out.index("{"):])
    except ValueError:
        report = {}
    if code != 0 or report.get("status") in ("unavailable", "refused"):
        write_result(args.root, args.task, "FAIL", {"diagnose_exit": code, "reason": report.get("reason")},
                     "diagnostics did not run", args.simulate)
        print(json.dumps({args.task: "FAIL", "reason": report.get("reason")}))
        return 1
    evidence = os.path.join(task_path, "evidence-%s.json" % datetime.datetime.now().strftime("%H%M%S"))
    if find_leaks(report):
        write_result(args.root, args.task, "FAIL", {"reason": "evidence_leak"}, "", args.simulate)
        return 1
    with open(evidence, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
    status, checks = evaluate_diagnosis(args.task, report, args.expect_host_signal)
    write_result(args.root, args.task, status, checks, "", args.simulate)
    print(json.dumps({args.task: status, "checks": checks}))
    return 0 if status == "PASS" else 1


def evaluate_soak(result, planned_rounds):
    """Pure function: soak summary -> (status, checks)."""
    checks = {"soak_status": result.get("status"), "rounds": result.get("rounds"),
              "ok_rounds": result.get("ok_rounds"),
              "mcp_unavailable_rounds": result.get("mcp_unavailable_rounds"),
              "planned_rounds": planned_rounds}
    ok = (result.get("status") == "completed" and result.get("rounds") == planned_rounds
          and result.get("ok_rounds") == planned_rounds and result.get("mcp_unavailable_rounds") == 0
          and result.get("relay_affected") is False and planned_rounds >= 120)
    # A short smoke run can never pass W12: it must cover at least ~2 h at 60 s.
    return ("PASS" if ok else "FAIL"), checks


def cmd_soak(args):
    from devtools_diagnostics import soak
    from devtools_session import DevToolsSession, DevToolsUnavailable
    rounds = max(1, int(args.hours * 3600 / args.interval))
    try:
        session = DevToolsSession(args.node, args.entry, dedicated_profile=args.profile, headless=False)
        session.start()
    except DevToolsUnavailable as error:
        write_result(args.root, "W12", "FAIL", {"reason": error.reason}, "", args.simulate)
        print(json.dumps({"W12": "FAIL", "reason": error.reason}))
        return 1
    try:
        result = soak(session, args.extension_id, rounds, args.interval)
    finally:
        session.close()
    status, checks = evaluate_soak(result, rounds)
    write_result(args.root, "W12", status, checks, "smoke run" if rounds < 120 else "", args.simulate)
    print(json.dumps({"W12": status, "checks": checks}))
    return 0 if status == "PASS" else 1


def cmd_record(args):
    path = write_result(args.root, args.task, args.status, {"operator_recorded": True},
                        args.note, args.simulate)
    print(json.dumps({args.task: args.status, "file": path}))
    return 0


def cmd_leakscan(args):
    base = os.path.join(args.root, "evidence", args.date or today())
    bad = []
    for dirpath, _dirs, names in os.walk(base):
        for name in names:
            if name.endswith(".json"):
                with open(os.path.join(dirpath, name), "r", encoding="utf-8") as handle:
                    try:
                        data = json.load(handle)
                    except ValueError:
                        bad.append((name, "unreadable"))
                        continue
                leaks = find_leaks(data)
                bad.extend((name, kind) for _, kind in leaks)
    print(json.dumps({"leaks": bad}))
    return 1 if bad else 0


def cmd_verdict(args):
    overall, rows = verdict(load_results(args.root, args.date))
    print(json.dumps({"overall": overall, "tasks": dict(rows)}, indent=2))
    return 0 if overall == "ACCEPTED" else 1


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", required=True)
    parser.add_argument("--simulate", action="store_true", help="unit tests only; labels results 'simulated'")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("env").set_defaults(fn=cmd_env)
    p = sub.add_parser("w1")
    p.add_argument("--dist", action="store_true")
    p.set_defaults(fn=cmd_w1)
    p = sub.add_parser("diagnose")
    p.add_argument("--task", required=True, choices=("W3", "W4", "W5"))
    p.add_argument("--node", required=True)
    p.add_argument("--entry", required=True)
    p.add_argument("--extension-id", default="jeelmedmciafjnfdpnjgbgipplcddhka")
    p.add_argument("--extension-dir", default=None)
    p.add_argument("--profile", default=None)
    p.add_argument("--headed", action="store_true")
    p.add_argument("--expect-host-signal", default=None,
                   choices=("native_host_not_registered", "native_host_connected", "native_host_disconnected"))
    p.set_defaults(fn=cmd_diagnose)
    p = sub.add_parser("soak")
    p.add_argument("--node", required=True)
    p.add_argument("--entry", required=True)
    p.add_argument("--profile", required=True)
    p.add_argument("--extension-id", default="jeelmedmciafjnfdpnjgbgipplcddhka")
    p.add_argument("--hours", type=float, default=2.0)
    p.add_argument("--interval", type=float, default=60.0)
    p.set_defaults(fn=cmd_soak)
    p = sub.add_parser("record")
    p.add_argument("--task", required=True, choices=TASKS)
    p.add_argument("--status", required=True, choices=STATUSES)
    p.add_argument("--note", default="")
    p.set_defaults(fn=cmd_record)
    p = sub.add_parser("leakscan")
    p.add_argument("--date", default=None)
    p.set_defaults(fn=cmd_leakscan)
    p = sub.add_parser("verdict")
    p.add_argument("--date", default=None)
    p.set_defaults(fn=cmd_verdict)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except HarnessError as error:
        print(json.dumps({"refused": str(error)}))
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
