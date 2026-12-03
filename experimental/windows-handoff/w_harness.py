r"""Windows acceptance harness for RC15 (tasks W0-W10).

Records results as JSON under  <root>\evidence\<date>\W<n>\result.json.
It REFUSES to write a "windows_real_chrome" result anywhere except on Windows,
so a cloud/Linux run can never be mistaken for Windows acceptance. Statuses:
PASS, FAIL, NOT_RUN, BLOCKED (needs something the operator must supply).
Manual steps are recorded with `record`; the overall verdict is NOT_ACCEPTED
unless every task W1-W14 is PASS.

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

TASKS = tuple("W%d" % n for n in range(1, 15))
STATUSES = ("PASS", "FAIL", "NOT_RUN", "BLOCKED")
ACCEPTANCE_BASELINE = "6fb9e7ba1b09872da9ae677d38f2a00aa933099a"
CANDIDATE_ZIP = "rc15-candidate-b156d5b.zip"
CANDIDATE_SHA256 = "6a1860bad80c42a54740f3a18d165d51faf02e1f641e823177e80a5587338280"
PINNED_MCP = "chrome-devtools-mcp@1.15.0"
PINNED_INTEGRITY = "sha512-aTzn91oqq4e/uHE8NJvXF21yGS4svisILdBisKJ1jx1BZEuxRbuZTokCAYe2cD7KimB3MY/PTJH4gkIPMu67Pw=="


class HarnessError(Exception):
    pass


def environment_label(simulate=False):
    if simulate:
        return "simulated"
    if sys.platform == "win32":
        return "windows_real_chrome"
    raise HarnessError("not_windows: refusing to write a windows_real_chrome result on " + sys.platform)


def today():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d")


def task_dir(root, task, date=None):
    if task not in TASKS + ("W0",):
        raise HarnessError("unknown_task")
    path = os.path.join(root, "evidence", date or today(), task)
    os.makedirs(path, exist_ok=True)
    return path


def local_commit(revision):
    """Resolve a harness-selected revision against the local checkout."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    try:
        result = subprocess.run(
            ["git", "--no-replace-objects", "-C", REPO, "rev-parse", "--verify",
             revision + "^{commit}"],
            capture_output=True, text=True, encoding="ascii", errors="replace",
            env=env, timeout=60, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    sha = result.stdout.rstrip("\r\n")
    return sha if re.fullmatch(r"[0-9a-f]{40}", sha) else None


def find_evidence_leaks(body, *, w0_result=False):
    """Scan the entire document, including keys, with fixed W0 metadata exceptions."""
    if w0_result and isinstance(body, dict) and body.get("task") == "W0":
        checks = body.get("checks")
        if isinstance(checks, dict):
            checks = dict(checks)
            sha = checks.get("git_sha")
            if isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}", sha):
                if sha == local_commit("HEAD") or (
                    sha == ACCEPTANCE_BASELINE and sha == local_commit(ACCEPTANCE_BASELINE)
                ):
                    checks["git_sha"] = None
            if checks.get("candidate_zip_sha256") == CANDIDATE_SHA256:
                checks["candidate_zip_sha256"] = None
            if checks.get("pinned_mcp") == PINNED_MCP:
                checks["pinned_mcp"] = None
            body = dict(body, checks=checks)
    return find_leaks(body)


def write_result(root, task, status, checks=None, notes="", simulate=False, date=None):
    if status not in STATUSES:
        raise HarnessError("bad_status")
    label = environment_label(simulate)
    body = {"task": task, "status": status, "environment": label,
            "recorded_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "checks": checks or {}, "notes": str(notes)}
    leaks = find_evidence_leaks(body, w0_result=task == "W0")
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
    """ACCEPTED only when every W1-W14 is a PASS recorded on Windows."""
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
    info = {"platform": sys.platform, "python": sys.version.split()[0],
            "git_sha": local_commit("HEAD") or "unavailable"}
    try:
        zip_sha = hash_file(os.path.join(REPO, "candidate", "rc15", CANDIDATE_ZIP))
        info["candidate_zip_sha256"] = zip_sha if zip_sha == CANDIDATE_SHA256 else "mismatch"
    except OSError:
        info["candidate_zip_sha256"] = "unavailable"
    for name, cmd in (("node", ["node", "--version"]), ("npm", ["npm", "--version"]),
                      ("git_branch", ["git", "-C", REPO, "branch", "--show-current"]),
                      ("git_dirty", ["git", "-C", REPO, "status", "--porcelain"])):
        try:
            code, out = run(cmd, timeout=60)
            info[name] = (out.strip() if name != "git_dirty" else bool(out.strip())) if code == 0 else "unavailable"
        except (OSError, subprocess.TimeoutExpired):
            info[name] = "unavailable"
    info["pinned_mcp"] = PINNED_MCP
    status = "PASS" if (sys.platform == "win32" and not args.simulate and info["git_dirty"] is False
                        and info["git_sha"] != "unavailable"
                        and info["candidate_zip_sha256"] == CANDIDATE_SHA256) else "FAIL"
    path = write_result(args.root, "W0", status, info, "environment report", args.simulate)
    print(json.dumps({"W0": status, "file": path}))
    return 0 if status == "PASS" else 1


TEST_ID_RE = re.compile(r"^(FAIL|ERROR): (\S+) \(([A-Za-z0-9_.]+)\)")


def failing_tests(text, limit=50):
    """unittest FAIL/ERROR headers -> ["FAIL module.Class.test", ...]. Only identifiers,
    never assertion text, so the list is safe for result.json."""
    out = []
    for line in (text or "").splitlines():
        m = TEST_ID_RE.match(line.strip())
        if m:
            name = m.group(3) if m.group(3).endswith(m.group(2)) else m.group(3) + "." + m.group(2)
            out.append("%s %s" % (m.group(1), name))
    return out[:limit]


def save_log(root, task, name, text):
    """Raw output next to result.json (plain text, for the operator; not JSON evidence)."""
    path = os.path.join(task_dir(root, task), name)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text or "")
    return name


def cmd_w1(args):
    code, out = run([sys.executable, os.path.join(REPO, "tests", "run_tests.py"), "--suite", "core"], REPO)
    counts = parse_unittest_counts(out)
    checks = {"core_suite_exit": code, "counts": counts, "core_failing_tests": failing_tests(out),
              "core_log": save_log(args.root, "W1", "w1-core-output.txt", out)}
    ok = code == 0 and counts and counts["failures"] == 0 and counts["errors"] == 0
    if args.dist:
        dcode, dout = run([sys.executable, os.path.join(REPO, "tests", "build_dist.py"), "--out",
                           os.path.join(args.root, "dist-%s" % today()), "--verify"], REPO)
        checks["dist_verify_exit"] = dcode
        checks["dist_counts"] = parse_unittest_counts(dout)
        checks["dist_failing_tests"] = failing_tests(dout)
        checks["dist_log"] = save_log(args.root, "W1", "w1-dist-output.txt", dout)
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
    cmd += ["--settle-seconds", str(args.settle_seconds)]
    cmd += ["--extra-flag=--chromeArg=--load-extension=" + args.extension_dir] if args.extension_dir else []
    task_path = task_dir(args.root, args.task)
    try:
        code, out = run(cmd, REPO, timeout=300)
    except subprocess.TimeoutExpired:
        write_result(args.root, args.task, "FAIL", {"reason": "diagnostics_timeout"},
                     "", args.simulate)
        return 1
    try:
        report = json.loads(out[out.index("{"):])
    except ValueError:
        report = {}
    if code != 0 or report.get("status") in ("unavailable", "refused"):
        write_result(args.root, args.task, "FAIL", {"diagnose_exit": code, "reason": report.get("reason")},
                     "diagnostics did not run", args.simulate)
        print(json.dumps({args.task: "FAIL", "reason": report.get("reason")}))
        return 1
    status, checks = store_diagnosis(args.root, args.task, report, args.expect_host_signal,
                                     args.simulate)
    print(json.dumps({args.task: status, "checks": checks}))
    return 0 if status == "PASS" else 1


def store_diagnosis(root, task, report, expect_host_signal=None, simulate=False, notes=""):
    """Leak-scan, keep the evidence file, evaluate, write result.json."""
    task_path = task_dir(root, task)
    evidence = os.path.join(task_path, "evidence-%s.json" % datetime.datetime.now().strftime("%H%M%S%f"))
    if find_evidence_leaks(report):
        write_result(root, task, "FAIL", {"reason": "evidence_leak"}, "", simulate)
        return "FAIL", {"reason": "evidence_leak"}
    with open(evidence, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
    status, checks = evaluate_diagnosis(task, report, expect_host_signal)
    sw = report.get("checks", {}).get("service_worker", {})
    readiness = report.get("checks", {}).get("readiness", {})
    checks = dict(checks, worker_state=sw.get("worker_state"),
                  readiness_polls=readiness.get("polls"),
                  first_listed_after_seconds=readiness.get("first_listed_after_seconds"),
                  page_kinds=report.get("checks", {}).get("pages", {}).get("page_kinds"))
    write_result(root, task, status, checks, notes, simulate)
    return status, checks


# ---- candidate 2 (P0-A) breaker checks, run inside the persistent session ------------------
C2_CHECKS = ("breaker_open", "still_quiet", "breaker_kept", "breaker_reset", "link_confirmed")
C2_HELP = {
    "breaker_open": "S1, host NOT registered, at least 40 s after the session started",
    "still_quiet": "S1, at least 120 s after breaker_open, nothing touched",
    "breaker_kept": "S1, after stopping the worker in chrome://serviceworker-internals and waking it "
                    "(chrome://extensions -> 'service worker' link); NOT a reload",
    "breaker_reset": "S1, within 20 s after pressing reload on the extension in chrome://extensions",
    "link_confirmed": "S2, host registered, right after `adapter.py ... health --site chatgpt`",
}


def _sw_facts(sw):
    link = sw.get("link_state") if isinstance(sw.get("link_state"), dict) else {}
    return {"worker_id": sw.get("worker_id"), "host_signal": sw.get("host_signal"),
            "reconnect_attempts": sw.get("reconnect_attempts"), "port_open_lines": sw.get("port_open_lines"),
            "circuit_open_lines": sw.get("circuit_open_lines"), "circuit_reset_lines": sw.get("circuit_reset_lines"),
            "link_recorded": link.get("link_recorded"), "circuit_open": link.get("circuit_open"),
            "reconnects": link.get("reconnects"), "confirmed_drops": link.get("confirmed_drops")}


def evaluate_c2(name, sw, previous):
    """Pure: (status, checks). ``previous`` maps check name -> its stored facts (or absent)."""
    f = _sw_facts(sw)
    reasons = []
    if sw.get("status") != "pass" or not f["link_recorded"]:
        reasons.append("worker_or_link_unobserved")
    elif name == "breaker_open":
        if not (f["circuit_open"] is True and f["reconnects"] == 5 and (f["circuit_open_lines"] or 0) >= 1
                and f["host_signal"] == "native_host_not_registered"):
            reasons.append("breaker_not_open")
    elif name == "still_quiet":
        base = previous.get("breaker_open")
        if not base:
            reasons.append("needs_breaker_open_first")
        elif not (f["worker_id"] == base["worker_id"] and f["circuit_open"] is True
                  and f["reconnects"] == 5 and f["port_open_lines"] == base["port_open_lines"]):
            reasons.append("attempts_continued")
    elif name == "breaker_kept":
        base = previous.get("still_quiet") or previous.get("breaker_open")
        if not base:
            reasons.append("needs_breaker_open_first")
        elif f["worker_id"] == base["worker_id"]:
            reasons.append("worker_not_restarted")
        elif not (f["circuit_open"] is True and f["reconnects"] == 5):
            reasons.append("breaker_lost_on_restart")
    elif name == "breaker_reset":
        base = previous.get("breaker_kept")
        if not base:
            reasons.append("needs_breaker_kept_first")
        elif f["worker_id"] == base["worker_id"]:
            reasons.append("extension_not_reloaded")
        elif not (f["circuit_open"] is False and f["reconnects"] < 5):
            reasons.append("breaker_not_reset")
    elif name == "link_confirmed":
        if not (f["host_signal"] == "native_host_connected" and f["circuit_open"] is False
                and f["reconnects"] == 0 and (f["reconnect_attempts"] or 0) <= 1):
            reasons.append("no_confirmed_host_link")
    else:
        reasons.append("unknown_check")
    return ("FAIL" if reasons else "PASS"), {"check": name, "facts": f, "reasons": reasons}


def _c2_dir(root):
    return task_dir(root, "W4")


def load_c2(root):
    """Latest stored result per candidate-2 check (today's W4 directory)."""
    out = {}
    base = _c2_dir(root)
    for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        m = re.match(r"^c2-([a-z_]+)-\d+\.json$", name)
        if m:
            with open(os.path.join(base, name), encoding="utf-8") as handle:
                out[m.group(1)] = json.load(handle)
    return out


def store_c2(root, name, status, checks, simulate=False):
    body = {"check": name, "status": status, "environment": environment_label(simulate),
            "recorded_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "result": checks}
    if find_evidence_leaks(body):
        raise HarnessError("evidence_leak")
    path = os.path.join(_c2_dir(root), "c2-%s-%s.json" % (name, datetime.datetime.now().strftime("%H%M%S%f")))
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(body, handle, indent=2, sort_keys=True)
    return path


def cmd_w4_gate(args):
    """W4 PASS only when every candidate-2 breaker check passed on Windows today."""
    stored = load_c2(args.root)
    missing = [c for c in C2_CHECKS if c not in stored]
    failed = [c for c in C2_CHECKS if c in stored and stored[c]["status"] != "PASS"]
    wrong_env = [c for c in C2_CHECKS if c in stored and stored[c]["environment"] != "windows_real_chrome"]
    ok = not (missing or failed or wrong_env)
    checks = {"missing": missing, "failed": failed, "not_windows": wrong_env, "checks": list(C2_CHECKS)}
    write_result(args.root, "W4", "PASS" if ok else "FAIL", checks, "candidate 2 breaker gate", args.simulate)
    print(json.dumps({"W4": "PASS" if ok else "FAIL", "checks": checks}))
    return 0 if ok else 1


# ---- persistent session: ONE MCP server, ONE MCP-launched Chrome, many observations -------
SESSION_MAX_MINUTES = 300          # W12 + W14 run 2 h side by side; hard upper bound
W3_MAX_ATTEMPTS = 3
WAKE_HINT = ("worker not listed. In THIS test window open chrome://extensions, press the reload "
             "icon on 'Agent Relay Browser Adapter' (fires onInstalled, which starts the worker), "
             "then type w3 again. Refreshing a chat page does not wake it: content.js only "
             "messages the worker when a reply completes.")
SESSION_HELP = ("commands: w3 | w4 <native_host_not_registered|native_host_connected> | w5 | pages | "
                "c2 <breaker_open|still_quiet|breaker_kept|breaker_reset|link_confirmed> | "
                "soak <hours> <interval_s> | w6 <chatgpt|muse> <minutes> <samples.jsonl> | status | quit")


def _command_source(args, stop):
    """Lines from stdin, or from a control file other shells append to. A
    reader thread feeds a queue so the session deadline is always honoured."""
    import queue
    import threading
    import time as _time
    lines = queue.Queue()
    control = getattr(args, "control_file", None)

    def from_stdin():
        for line in sys.stdin:
            lines.put(line)
        lines.put("quit")

    # Only lines appended after the session started count: a command left in
    # the file by an earlier session must never be replayed.
    try:
        start_offset = os.path.getsize(control) if control else 0
    except OSError:
        start_offset = 0

    def from_file():
        offset = start_offset
        while not stop.is_set():
            try:
                with open(control, "r", encoding="utf-8") as handle:
                    handle.seek(offset)
                    chunk = handle.read()
                    offset = handle.tell()
            except OSError:
                chunk = ""
            for line in chunk.splitlines():
                lines.put(line)
            _time.sleep(1.0)

    threading.Thread(target=from_file if control else from_stdin, daemon=True).start()
    return lines


def _session_pages(session, ext):
    from devtools_diagnostics import check_pages
    pages = check_pages(session, ext)
    return {k: pages.get(k) for k in ("status", "reason", "page_kinds", "origin_classes",
                                      "service_workers", "only_internal_pages")}


def run_session_command(state, words):
    """Dispatch one whitelisted command. Returns a JSON-able dict."""
    from devtools_diagnostics import collect, soak
    args, session = state["args"], state["session"]
    name = words[0].lower() if words else ""
    ext = args.extension_id
    if name == "pages":
        return {"pages": _session_pages(session, ext)}
    if name == "status":
        return {"session_state": session.state, "restarts": session.restarts,
                "w3_attempts": state["w3_attempts"], "commands": state["commands"]}
    if name in ("w3", "w4", "w5"):
        task = name.upper()
        expect = None
        if task == "W3":
            if state["w3_attempts"] >= W3_MAX_ATTEMPTS:
                return {"W3": "refused", "reason": "w3_attempts_exhausted"}
            state["w3_attempts"] += 1
        if task == "W4":
            if len(words) != 2 or words[1] not in ("native_host_not_registered", "native_host_connected"):
                return {"error": "usage", "help": SESSION_HELP}
            expect = words[1]
        report = collect(session, ext, environment_label(args.simulate),
                         settle_seconds=args.settle_seconds, sleep=state["sleep"], clock=state["clock"])
        note = "persistent session, attempt %d" % state["w3_attempts"] if task == "W3" else \
            "persistent session"
        status, checks = store_diagnosis(args.root, task, report, expect, args.simulate, note)
        out = {task: status, "checks": checks}
        if task == "W3" and status != "PASS" and checks.get("worker_state") in ("not_observed", "suspended"):
            out["next"] = WAKE_HINT if state["w3_attempts"] < W3_MAX_ATTEMPTS else \
                "3 attempts used: record W3 FAIL (not_listed) and report it; do not loop."
        return out
    if name == "c2":
        if len(words) != 2 or words[1] not in C2_CHECKS:
            return {"error": "usage", "help": SESSION_HELP}
        from devtools_diagnostics import check_service_worker, observe_service_worker
        observe_service_worker(session, ext, min(args.settle_seconds, 20), sleep=state["sleep"],
                               clock=state["clock"])
        sw = check_service_worker(session, ext)
        status, checks = evaluate_c2(words[1], sw, {k: v["result"]["facts"] for k, v in load_c2(args.root).items()
                                                    if v["status"] == "PASS"})
        store_c2(args.root, words[1], status, checks, args.simulate)
        out = {"c2": words[1], "status": status, "checks": checks}
        if status != "PASS":
            out["when"] = C2_HELP[words[1]]
        return out
    if name == "soak":
        try:
            hours, interval = float(words[1]), float(words[2])
        except (IndexError, ValueError):
            return {"error": "usage", "help": SESSION_HELP}
        rounds = max(1, int(hours * 3600 / max(interval, 1.0)))
        result = soak(session, ext, rounds, interval, sleep=state["sleep"])
        status, checks = evaluate_soak(result, rounds)
        write_result(args.root, "W12", status, checks,
                     "persistent session" + (", smoke run" if rounds < 120 else ""), args.simulate)
        return {"W12": status, "checks": checks}
    if name == "w6":
        if len(words) != 4 or words[1] not in ("chatgpt", "muse") or not args.skill_root:
            return {"error": "usage", "help": SESSION_HELP, "needs": "--skill-root for w6"}
        try:
            minutes = float(words[2])
        except ValueError:
            return {"error": "usage", "help": SESSION_HELP}
        w6 = argparse.Namespace(skill_root=args.skill_root, site=words[1], samples=words[3],
                                extension_id=ext, minutes=minutes, interval=3.0, simulate=args.simulate)
        return {"W6_collection": w6_collect(session, w6)}
    return {"error": "unknown_command", "help": SESSION_HELP}


def cmd_session(args):
    """One long-lived observe-only MCP session for W3-W6 and W12 (see TASKBOOK)."""
    import threading
    import time as _time
    from devtools_diagnostics import observe_service_worker
    from devtools_session import DevToolsSession, DevToolsUnavailable
    environment_label(args.simulate)
    factory = getattr(args, "session_factory", None) or DevToolsSession
    clock = getattr(args, "clock", None) or _time.monotonic
    minutes = min(max(args.max_minutes, 1.0), SESSION_MAX_MINUTES)
    deadline = clock() + minutes * 60
    extra = ("--chromeArg=--load-extension=" + args.extension_dir,) if args.extension_dir else ()
    try:
        session = factory(args.node, args.entry, extra_flags=extra, dedicated_profile=args.profile,
                          headless=not args.headed)
        session.start()
    except DevToolsUnavailable as error:
        print(json.dumps({"session": "unavailable", "reason": error.reason}))
        return 2
    stop = threading.Event()
    state = {"args": args, "session": session, "w3_attempts": 0, "commands": 0,
             "sleep": getattr(args, "sleep", None) or _time.sleep, "clock": clock}
    try:
        # The first list_pages launches Chrome: wait (bounded) until it answers.
        ready, _snap = observe_service_worker(session, args.extension_id, args.settle_seconds,
                                              sleep=state["sleep"], clock=clock)
        print(json.dumps({"session": "ready" if ready["status"] == "pass" else "unavailable",
                          "readiness": ready, "max_minutes": minutes, "help": SESSION_HELP}), flush=True)
        if ready["status"] != "pass":
            if ready.get("reason") == "profile_in_use":
                print(json.dumps({"next": "close ONLY the Chrome window that uses the dedicated test "
                                          "profile, then start the session again"}), flush=True)
            return 2
        lines = _command_source(args, stop)
        import queue
        while clock() < deadline:
            try:
                line = lines.get(timeout=1.0)
            except queue.Empty:
                continue
            words = line.strip().split()
            if not words:
                continue
            if words[0].lower() == "quit":
                break
            state["commands"] += 1
            try:
                out = run_session_command(state, words)
            except HarnessError as error:
                out = {"refused": str(error)}
            print(json.dumps(out, sort_keys=True), flush=True)
        else:
            print(json.dumps({"session": "deadline_reached", "max_minutes": minutes}), flush=True)
    finally:
        stop.set()
        # Upstream closes the Chrome it launched (and only that one) when its stdin ends.
        session.close()
        print(json.dumps({"session": "closed", "commands": state["commands"]}), flush=True)
    return 0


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


# ---- identity: prove the relay under test is the installed RC15 candidate ----------------
def hash_file(path):
    import hashlib
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_installed_identity(install_dir, zip_path, host_name="com.agentrelay.host.rc15"):
    """Compare an installed directory with the candidate ZIP file by file.

    Returns {"ok": bool, "problems": [...], "checked": n}. Runtime state
    (orchestrator/state, __pycache__, test outputs) is ignored; every shipped
    file must exist unchanged. An RC14 directory, a source checkout, or an
    edited install all fail. Pure file I/O, so it runs anywhere."""
    import zipfile
    problems = []
    with zipfile.ZipFile(zip_path) as zf:
        manifest = json.loads(zf.read("MANIFEST.json").decode("utf-8"))
        zip_manifest_sha = __import__("hashlib").sha256(zf.read("MANIFEST.json")).hexdigest()
    files = manifest.get("files", {})
    for rel, want in sorted(files.items()):
        path = os.path.join(install_dir, *rel.split("/"))
        if not os.path.isfile(path):
            problems.append("missing:" + rel)
        elif hash_file(path) != want:
            problems.append("modified:" + rel)
    installed_manifest = os.path.join(install_dir, "MANIFEST.json")
    if not os.path.isfile(installed_manifest):
        problems.append("missing:MANIFEST.json")
    elif hash_file(installed_manifest) != zip_manifest_sha:
        problems.append("manifest_differs_from_candidate")
    record = os.path.join(install_dir, "install-manifest.json")
    try:
        with open(record, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if data.get("host_name") != host_name:
            problems.append("host_name_is_%s" % str(data.get("host_name"))[:40])
        if os.path.normcase(os.path.abspath(data.get("dest_dir", ""))) != \
                os.path.normcase(os.path.abspath(install_dir)):
            problems.append("install_record_points_elsewhere")
    except (OSError, ValueError):
        problems.append("missing_or_unreadable:install-manifest.json")
    for forbidden in (".git", "experimental"):
        if os.path.exists(os.path.join(install_dir, forbidden)):
            problems.append("must_not_exist:" + forbidden)
    return {"ok": not problems, "problems": problems[:20], "checked": len(files)}


# Candidate 2 extension identity (P0-A: bounded reconnects need chrome.storage.session).
EXPECTED_EXTENSION_VERSION = "1.0.3"
EXPECTED_EXTENSION_PERMISSIONS = ("nativeMessaging", "storage", "tabs")
EXPECTED_HOST_PERMISSIONS = ("https://chatgpt.com/*", "https://muse.ai/*")


def check_extension_identity(ext_dir, zip_path=None):
    """Version and exact permissions of an extension directory; with ``zip_path`` the
    manifest must also be byte-identical to the candidate's. Returns a list of problems."""
    import zipfile
    problems = []
    path = os.path.join(ext_dir, "manifest.json")
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
        manifest = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError):
        return ["extension_manifest_unreadable"]
    if manifest.get("version") != EXPECTED_EXTENSION_VERSION:
        problems.append("extension_version_is_%s" % str(manifest.get("version"))[:20])
    if tuple(sorted(manifest.get("permissions") or [])) != EXPECTED_EXTENSION_PERMISSIONS:
        problems.append("extension_permissions_differ")
    if tuple(sorted(manifest.get("host_permissions") or [])) != EXPECTED_HOST_PERMISSIONS:
        problems.append("extension_host_permissions_differ")
    if zip_path:
        with zipfile.ZipFile(zip_path) as zf:
            if zf.read("transport/extension/manifest.json") != raw:
                problems.append("extension_manifest_differs_from_candidate")
    return problems


def cmd_ident(args):
    result = check_installed_identity(args.install_dir, args.zip, args.host_name)
    ext_problems = check_extension_identity(os.path.join(args.install_dir, "transport", "extension"))
    if getattr(args, "ext_dir", None):
        # The copy Chrome actually loads ($Ext, made by make_test_extension.py).
        ext_problems += ["loaded:" + p for p in check_extension_identity(args.ext_dir, args.zip)]
    checks = dict(result, install_dir_is_candidate_not_rc14=(
        os.path.normcase(os.path.abspath(args.install_dir)) != os.path.normcase(
            os.path.abspath(os.path.join(os.path.expanduser("~"), "agent-relay-skill")))),
        extension_identity_problems=ext_problems,
        extension_expected={"version": EXPECTED_EXTENSION_VERSION,
                            "permissions": list(EXPECTED_EXTENSION_PERMISSIONS)})
    ok = result["ok"] and checks["install_dir_is_candidate_not_rc14"] and not ext_problems
    label = environment_label(args.simulate)
    path = os.path.join(task_dir(args.root, "W0"), "identity-%s.json" % datetime.datetime.now().strftime("%H%M%S"))
    body = {"environment": label, "identity": "PASS" if ok else "FAIL", "checks": checks}
    if find_evidence_leaks(body):
        raise HarnessError("evidence_leak")
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(body, handle, indent=2, sort_keys=True)
    print(json.dumps({"identity": "PASS" if ok else "FAIL", "checks": checks}))
    return 0 if ok else 1


# ---- W6: quantified MCP accuracy against independent ground truth --------------------------
W6_MIN_SAMPLES = 30
W6_MIN_PER_STATE = 10
W6_THRESHOLDS = {"composer_detection": 0.95, "generation_state": 0.90, "stable_vs_completion": 0.90}


def score_w6(pairs):
    """pairs: [{"diag": {...}, "truth": {...}}]. Ground truth comes from sources that are NOT
    the MCP: the content script's health reply (composer_found, streaming) and the Native
    Host receipt (completed). Returns metrics and a PASS/FAIL verdict. Thresholds are
    acceptance criteria proposed by the harness author; the owner may tighten them."""
    ready = [p for p in pairs if p["truth"].get("ready")]
    composer_hits = sum(1 for p in ready if (p["diag"].get("composer_count") or 0) >= 1)
    gen = [p for p in pairs if p["truth"].get("streaming") is not None and p["diag"].get("reply_state")
           in ("streaming", "idle")]
    gen_hits = sum(1 for p in gen if (p["diag"]["reply_state"] == "streaming") == bool(p["truth"]["streaming"]))
    streaming_n = sum(1 for p in gen if p["truth"]["streaming"])
    idle_n = len(gen) - streaming_n
    stable = [p for p in pairs if p["diag"].get("stability") == "stable" and p["truth"].get("completed") is not None]
    stable_hits = sum(1 for p in stable if p["truth"]["completed"])
    false_stable = sum(1 for p in stable if not p["truth"]["completed"])

    def rate(hits, total):
        return round(hits / total, 4) if total else None
    metrics = {"samples": len(pairs), "ready_samples": len(ready),
               "composer_detection": rate(composer_hits, len(ready)),
               "generation_samples": len(gen), "streaming_samples": streaming_n, "idle_samples": idle_n,
               "generation_state": rate(gen_hits, len(gen)),
               "stable_samples": len(stable), "stable_vs_completion": rate(stable_hits, len(stable)),
               "false_stable": false_stable}
    reasons = []
    if len(pairs) < W6_MIN_SAMPLES:
        reasons.append("too_few_samples")
    if streaming_n < W6_MIN_PER_STATE or idle_n < W6_MIN_PER_STATE:
        reasons.append("too_few_per_generation_state")
    for name, minimum in W6_THRESHOLDS.items():
        value = metrics[name]
        if value is None or value < minimum:
            reasons.append("%s_below_%s" % (name, minimum))
    if false_stable:
        reasons.append("false_stable_before_completion")
    return {"status": "PASS" if not reasons else "FAIL", "metrics": metrics, "reasons": reasons,
            "authority": "none", "note": "accuracy of observation only; completion is decided by receipts"}


# ---- W6 data collection: MCP observation vs independent truth, one sample at a time -----------
def find_health_truth(obj):
    """Pull composer_found / streaming out of an adapter `health` reply (any nesting)."""
    found = {}

    def walk(node):
        if isinstance(node, dict):
            for key in ("composer_found", "streaming"):
                if key in node and isinstance(node[key], bool):
                    found.setdefault(key, node[key])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
    walk(obj)
    return found


def collect_w6_sample(session, own_extension_id, site, health_truth, now_iso, sleep=None):
    """One paired sample. ``health_truth`` is the content script's own view (adapter health):
    it does not come from the MCP, so it is a fair referee. Returns None when the site page is
    not visible to the diagnostics (counted by the caller as a missed observation)."""
    import time as _time
    from devtools_diagnostics import _snapshot, check_dom, observe_reply_stability
    from devtools_redact import origin_class
    pages, _workers = _snapshot(session)
    ids = [i for i, url in pages if origin_class(url, own_extension_id) == site]
    if not ids:
        return None
    dom = check_dom(session, ids[0], site)
    stab = observe_reply_stability(session, ids[0], site, samples=2, interval=0.5,
                                   sleep=sleep or _time.sleep)
    if dom.get("status") != "pass":
        return None
    return {"t": now_iso, "site": site,
            "diag": {"composer_count": dom["dom"]["composer_count"], "reply_state": dom["reply_state"],
                     "stability": stab.get("stability") if stab.get("status") == "pass" else None},
            "truth": {"ready": bool(health_truth.get("composer_found")),
                      "streaming": health_truth.get("streaming"), "completed": None}}


def parse_outbox_events(lines):
    """Extract (timestamp, site, event) from Native Host receipt envelopes."""
    from devtools_redact import origin_class

    events = []
    for line in lines:
        try:
            record = json.loads(line)
            timestamp = datetime.datetime.fromisoformat(record["ts"])
            envelope = record["envelope"]
            site = origin_class(envelope["origin"])
        except (ValueError, KeyError, TypeError):
            continue
        if record.get("direction") != "extension_to_coordinator" or timestamp.tzinfo is None:
            continue
        if site not in ("chatgpt", "muse"):
            continue
        if envelope.get("type") == "send_result" and envelope.get("ok") is True:
            events.append((timestamp, site, "sent"))
        elif envelope.get("type") == "reply_complete":
            events.append((timestamp, site, "complete"))
    return sorted(events, key=lambda event: event[0])


def annotate_completed(samples, events):
    """Use the latest send and completion for each sample's site."""
    out = []
    for sample in samples:
        timestamp = datetime.datetime.fromisoformat(sample["t"])
        completed = None
        for event_time, site, kind in events:
            if event_time > timestamp:
                break
            if site != sample["site"]:
                continue
            if kind == "sent":
                completed = False
            elif completed is not None:
                completed = True
        out.append(dict(sample, truth=dict(sample["truth"], completed=completed)))
    return out


def cmd_w6_annotate(args):
    with open(args.samples, "r", encoding="utf-8") as handle:
        samples = [json.loads(line) for line in handle if line.strip()]
    with open(args.outbox, "r", encoding="utf-8") as handle:
        events = parse_outbox_events(handle.read().splitlines())
    annotated = annotate_completed(samples, events)
    with open(args.samples + ".annotated", "w", encoding="utf-8", newline="\n") as handle:
        for s in annotated:
            handle.write(json.dumps(s, sort_keys=True) + "\n")
    print(json.dumps({"samples": len(annotated), "events": len(events),
                      "with_completion_truth": sum(1 for s in annotated if s["truth"]["completed"] is not None)}))
    return 0


def cmd_w6_run(args):
    """Bounded collection loop (default 10 minutes). Run it while the operator drives the installed candidate.
    Prefer the persistent `session` command (`w6 ...`): this one launches its own Chrome."""
    from devtools_session import DevToolsSession, DevToolsUnavailable
    environment_label(args.simulate)
    try:
        session = DevToolsSession(args.node, args.entry, dedicated_profile=args.profile, headless=False)
        session.start()
    except DevToolsUnavailable as error:
        print(json.dumps({"W6": "FAIL", "reason": error.reason}))
        return 1
    try:
        result = w6_collect(session, args)
    finally:
        session.close()
    print(json.dumps(result))
    return 0


def w6_collect(session, args):
    """The W6 sampling loop against an already running session."""
    import time as _time
    adapter = os.path.join(args.skill_root, "transport", "adapter.py")
    deadline = _time.monotonic() + min(args.minutes, 30) * 60
    taken = missed = 0
    with open(args.samples, "a", encoding="utf-8", newline="\n") as out:
        while _time.monotonic() < deadline:
            try:
                code, text = run([sys.executable, adapter, "--skill-root", args.skill_root, "health",
                                  "--site", args.site], timeout=60)
                truth = find_health_truth(json.loads(text[text.index("{"):])) if code == 0 else {}
            except (ValueError, subprocess.TimeoutExpired):
                truth = {}
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            try:
                sample = collect_w6_sample(session, args.extension_id, args.site, truth, now)
            except Exception:
                sample = None
            if sample is None or truth.get("streaming") is None:
                missed += 1
            else:
                out.write(json.dumps(sample, sort_keys=True) + "\n")
                out.flush()
                taken += 1
            _time.sleep(args.interval)
    return {"samples_taken": taken, "missed": missed, "file": args.samples}


def cmd_w6_score(args):
    pairs = []
    with open(args.samples, "r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                pairs.append(json.loads(line))
    result = score_w6(pairs)
    write_result(args.root, "W6", result["status"], {"w6": result["metrics"], "reasons": result["reasons"]},
                 "quantified against content-script health and Native Host receipts", args.simulate)
    print(json.dumps(result))
    return 0 if result["status"] == "PASS" else 1


# ---- W14: two hours of REAL continuous relay, scored on its own ----------------------------
W14_MIN_ROUNDS = 20
W14_MIN_SUCCESS = 0.95


def evaluate_relay_run(rounds, span_seconds):
    """rounds: [{"round":n,"sent":bool,"reply":bool,"uncertain":bool,"duplicate":bool,
                 "resent":bool,"stopped_safely":bool}]. Passing W12 (diagnostics stability) can
    never stand in for this: it scores the relay itself."""
    total = len(rounds)
    ok = sum(1 for r in rounds if r.get("sent") and r.get("reply") and not r.get("uncertain")
             and not r.get("duplicate") and not r.get("resent"))
    duplicates = sum(1 for r in rounds if r.get("duplicate"))
    resends = sum(1 for r in rounds if r.get("resent"))
    uncertain = sum(1 for r in rounds if r.get("uncertain"))
    unsafe = sum(1 for r in rounds if not (r.get("sent") and r.get("reply")) and not r.get("stopped_safely"))
    checks = {"rounds": total, "ok_rounds": ok, "success_rate": round(ok / total, 4) if total else None,
              "duplicates": duplicates, "resends": resends, "uncertain": uncertain,
              "failures_not_stopped_safely": unsafe, "span_seconds": span_seconds}
    reasons = []
    if span_seconds < 7200:
        reasons.append("shorter_than_two_hours")
    if total < W14_MIN_ROUNDS:
        reasons.append("too_few_rounds")
    if checks["success_rate"] is None or checks["success_rate"] < W14_MIN_SUCCESS:
        reasons.append("success_rate_below_%s" % W14_MIN_SUCCESS)
    for name in ("duplicates", "resends", "failures_not_stopped_safely"):
        if checks[name]:
            reasons.append("%s_must_be_zero" % name)
    return {"status": "PASS" if not reasons else "FAIL", "checks": checks, "reasons": reasons}


def cmd_w14_score(args):
    rounds = []
    with open(args.rounds, "r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rounds.append(json.loads(line))
    result = evaluate_relay_run(rounds, args.span_seconds)
    write_result(args.root, "W14", result["status"], dict(result["checks"], reasons=result["reasons"]), "",
                 args.simulate)
    print(json.dumps(result))
    return 0 if result["status"] == "PASS" else 1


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
                path = os.path.join(dirpath, name)
                try:
                    with open(path, "r", encoding="utf-8") as handle:
                        data = json.load(handle)
                except (OSError, ValueError):
                    bad.append(("evidence JSON", "unreadable"))
                    continue
                w0_result = os.path.relpath(path, base) == os.path.join("W0", "result.json")
                leaks = find_evidence_leaks(data, w0_result=w0_result)
                bad.extend(("evidence JSON", kind) for _, kind in leaks)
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
    p.add_argument("--settle-seconds", type=float, default=30.0,
                   help="bounded wait for the freshly launched browser to list the worker (max 120)")
    p.set_defaults(fn=cmd_diagnose)
    p = sub.add_parser("session", help="one persistent observe-only MCP session (W3-W6, W12)")
    p.add_argument("--node", required=True)
    p.add_argument("--entry", required=True)
    p.add_argument("--profile", required=True)
    p.add_argument("--headed", action="store_true")
    p.add_argument("--extension-id", default="jeelmedmciafjnfdpnjgbgipplcddhka")
    p.add_argument("--extension-dir", default=None)
    p.add_argument("--skill-root", default=None, help="installed candidate (only for w6)")
    p.add_argument("--settle-seconds", type=float, default=30.0)
    p.add_argument("--max-minutes", type=float, default=180.0)
    p.add_argument("--control-file", default=None,
                   help="read commands appended to this file instead of stdin")
    p.set_defaults(fn=cmd_session)
    p = sub.add_parser("w4-gate", help="candidate 2: W4 from the five c2 breaker checks")
    p.set_defaults(fn=cmd_w4_gate)
    p = sub.add_parser("soak")
    p.add_argument("--node", required=True)
    p.add_argument("--entry", required=True)
    p.add_argument("--profile", required=True)
    p.add_argument("--extension-id", default="jeelmedmciafjnfdpnjgbgipplcddhka")
    p.add_argument("--hours", type=float, default=2.0)
    p.add_argument("--interval", type=float, default=60.0)
    p.set_defaults(fn=cmd_soak)
    p = sub.add_parser("ident")
    p.add_argument("--install-dir", required=True)
    p.add_argument("--zip", required=True)
    p.add_argument("--host-name", default="com.agentrelay.host.rc15b",
                   help="candidate 2 connection name (candidate 1 used com.agentrelay.host.rc15)")
    p.add_argument("--ext-dir", default=None, help="the extension directory Chrome loads ($Ext)")
    p.set_defaults(fn=cmd_ident)
    p = sub.add_parser("w6-run")
    p.add_argument("--node", required=True)
    p.add_argument("--entry", required=True)
    p.add_argument("--profile", required=True)
    p.add_argument("--skill-root", required=True, help="the INSTALLED candidate directory, not the source tree")
    p.add_argument("--site", required=True, choices=("chatgpt", "muse"))
    p.add_argument("--samples", required=True)
    p.add_argument("--extension-id", default="jeelmedmciafjnfdpnjgbgipplcddhka")
    p.add_argument("--minutes", type=float, default=10.0)
    p.add_argument("--interval", type=float, default=3.0)
    p.set_defaults(fn=cmd_w6_run)
    p = sub.add_parser("w6-annotate")
    p.add_argument("--samples", required=True)
    p.add_argument("--outbox", required=True, help="<installed>\\orchestrator\\state\\native_host\\outbox.jsonl")
    p.set_defaults(fn=cmd_w6_annotate)
    p = sub.add_parser("w6-score")
    p.add_argument("--samples", required=True)
    p.set_defaults(fn=cmd_w6_score)
    p = sub.add_parser("w14-score")
    p.add_argument("--rounds", required=True)
    p.add_argument("--span-seconds", type=float, required=True)
    p.set_defaults(fn=cmd_w14_score)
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
