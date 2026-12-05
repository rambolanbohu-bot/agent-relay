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

# W15 (customer-mode authorization) from candidate 4; W16 (real-customer UAT-00..UAT-09 on the
# real sites, user + Codex) from candidate 5.
TASKS = tuple("W%d" % n for n in range(1, 17))


def tasks_for(candidate):
    """The tasks a candidate's verdict requires: W15 exists from candidate 4 on and W16 from
    candidate 5 on, so earlier candidates' verdicts are computed exactly as before."""
    if candidate in ("1", "2", "3"):
        return TASKS[:14]
    if candidate == "4":
        return TASKS[:15]
    return TASKS
STATUSES = ("PASS", "FAIL", "NOT_RUN", "BLOCKED")
ACCEPTANCE_BASELINE = "6fb9e7ba1b09872da9ae677d38f2a00aa933099a"
# Published candidate identities. Pinned here, never read from editable files.
CANDIDATES = {
    "1": {"zip": "rc15-candidate-b156d5b.zip",
          "sha256": "6a1860bad80c42a54740f3a18d165d51faf02e1f641e823177e80a5587338280",
          "build_commit": "b156d5b9d2b5c69021b5068bacd9bc81e663f327", "host_name": "com.agentrelay.host.rc15"},
    "2": {"zip": "rc15-candidate-2-b032ad3.zip",
          "sha256": "3ff3a4525a56ef0ec70585059fa7329d28a7d756391f38f596248c85bbfadb83",
          "build_commit": "b032ad3b6e17150f56525dfa425f2f830e2f4501", "host_name": "com.agentrelay.host.rc15b"},
    "3": {"zip": "rc15-candidate-3-2ae459d.zip",
          "sha256": "3784b11b84f05dc7443caf371ed3c754357ad05c4ab1947bff5064eca511b915",
          "build_commit": "2ae459dd64e0eb122ca5931075e8de10877a7522", "host_name": "com.agentrelay.host.rc15c"},
    "4": {"zip": "rc15-candidate-4-88ae202.zip",
          "sha256": "88b2fe9e62f4135c6191ece2f1889d39ccdd67aaed1cb86b5cccb51d4e51b1c0",
          "build_commit": "88ae202393c086bd68c10ce5e54ada18ad609e95", "host_name": "com.agentrelay.host.rc15d"},
    "5": {"zip": "rc15-candidate-5-bf0f63d.zip",
          "sha256": "2bc51a1e10b488509f2736e5dd5925e9bc3ec2415d9a31be8e53363ff9b2b53e",
          "build_commit": "bf0f63d7f7bf2c721f5cd01f79a7be6e6e2acc79", "host_name": "com.agentrelay.host.rc15e"},
    "6": {"zip": "rc15-candidate-6-5cd8cf5.zip",
          "sha256": "bdf622835be450123b0d1b3cf8c2fe8751190ab8192a032fc0b6aac6597fa46f",
          "build_commit": "5cd8cf54d96aef7ac9a61f2ae4628fd54d082488", "host_name": "com.agentrelay.host.rc15f"},
    "7": {"zip": "rc15-candidate-7-29e7e78.zip",
          "sha256": "c2c73a5b6ff5932e157e79303d62abed32508aa432e14c8d95c6f59a51380690",
          "build_commit": "29e7e78ffdd38fb163f8df69062c1269491c4707", "host_name": "com.agentrelay.host.rc15g"},
    "8": {"zip": "rc15-candidate-8-d792db5.zip",
          "sha256": "0a24f8cf457ef11faed34efa0cbdefc91ce280e8a7de8b047b32dc8b183d90f0",
          "build_commit": "d792db57efec7ecc9bc0b8661393edb458db07c6", "host_name": "com.agentrelay.host.rc15h"},
}
CURRENT_CANDIDATE = "8"            # the only candidate this harness writes evidence for
BATCHED = ("2", "3", "4", "5", "6", "7", "8")  # candidates whose evidence lives in acceptance batches
CANDIDATE_ZIP = CANDIDATES["1"]["zip"]          # candidate 1 (historical) names kept for older callers
CANDIDATE_SHA256 = CANDIDATES["1"]["sha256"]
# Paths whose content is the package; must be unchanged since the candidate's build commit.
PACKAGE_PATHS = ("executors", "orchestrator", "approvals", "transport", "install.py", "uninstall.py",
                 "install.bat", "uninstall.bat", "protocol", "windows_e2e_test", "tests", "docs",
                 "README.md", "SKILL.md", "LICENSE", "MANIFEST.json")
# Which candidate and acceptance batch every read/write of this process belongs to (set by main()).
ACTIVE = {"candidate": CURRENT_CANDIDATE, "batch": None}


def batch_re(candidate=None):
    return re.compile(r"^c%s-\d{8}T\d{6}Z$" % (candidate or ACTIVE["candidate"]))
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


def set_context(candidate=CURRENT_CANDIDATE, batch=None):
    if candidate not in CANDIDATES:
        raise HarnessError("unknown_candidate")
    if batch is not None and (candidate not in BATCHED or not batch_re(candidate).match(batch)):
        raise HarnessError("bad_batch_id")
    ACTIVE.update(candidate=candidate, batch=batch)


def require_current_candidate():
    """Evidence of superseded candidates is history: readable (verdict, leakscan), never written."""
    if ACTIVE["candidate"] != CURRENT_CANDIDATE:
        raise HarnessError("candidate_%s_evidence_is_historical_read_only" % ACTIVE["candidate"])


def batches_dir(root):
    return os.path.join(root, "evidence", "c" + ACTIVE["candidate"])


def work_dir(root):
    """Operator work files of the active candidate ($Root\\c3\\): never evidence."""
    return os.path.join(root, "c" + ACTIVE["candidate"])


def new_batch(root, now=None):
    """W0 starts an acceptance batch of the current candidate and binds the candidate identity to it."""
    require_current_candidate()
    cand = ACTIVE["candidate"]
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("c" + cand + "-%Y%m%dT%H%M%SZ")
    path = os.path.join(batches_dir(root), stamp)
    os.makedirs(path, exist_ok=False)
    ident = CANDIDATES[cand]
    with open(os.path.join(path, "batch.json"), "w", encoding="utf-8", newline="\n") as handle:
        json.dump({"batch": stamp, "candidate": cand, "zip_name": ident["zip"], "zip_sha256": ident["sha256"],
                   "build_commit": ident["build_commit"],
                   "created_utc": datetime.datetime.now(datetime.timezone.utc).isoformat()},
                  handle, indent=2, sort_keys=True)
    _write_current(root, stamp)
    ACTIVE["batch"] = stamp
    return stamp


def _write_current(root, stamp):
    """Replace CURRENT atomically, so a reader in another process never sees a partial id. On
    Windows the replace fails while a reader has the file open: retry briefly."""
    import time as _time
    target = os.path.join(batches_dir(root), "CURRENT")
    tmp = "%s.%d.tmp" % (target, os.getpid())
    with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(stamp + "\n")
    for attempt in range(200):  # up to ~10 s
        try:
            os.replace(tmp, target)
            return
        except PermissionError:
            if attempt == 199:
                os.remove(tmp)
                raise
            _time.sleep(0.05)


def _read_current(root):
    import time as _time
    path = os.path.join(batches_dir(root), "CURRENT")
    for attempt in range(50):
        try:
            with open(path, encoding="utf-8") as handle:
                return handle.read().strip()
        except PermissionError:  # Windows: being replaced right now
            if attempt == 49:
                raise
            _time.sleep(0.05)
        except OSError:
            raise HarnessError("no_batch: run env (W0) first") from None


def current_batch(root):
    """The batch this process works in: --batch, else evidence/c<N>/CURRENT. Identity re-checked.

    The resolved id is BOUND to the process (ACTIVE["batch"]) on first use: identity_fields()
    stamps it into every record, and a later `env` in another process that moves CURRENT cannot
    move this process's remaining writes to a different batch."""
    batch = ACTIVE.get("batch")
    if batch is None:
        batch = _read_current(root)
    if not batch_re().match(batch or ""):
        raise HarnessError("bad_batch_id")
    try:
        with open(os.path.join(batches_dir(root), batch, "batch.json"), encoding="utf-8") as handle:
            info = json.load(handle)
    except (OSError, ValueError):
        raise HarnessError("batch_identity_missing") from None
    cand = ACTIVE["candidate"]
    ident = CANDIDATES[cand]
    if (info.get("batch"), info.get("candidate"), info.get("zip_sha256"), info.get("build_commit")) != \
            (batch, cand, ident["sha256"], ident["build_commit"]):
        raise HarnessError("batch_identity_mismatch")
    ACTIVE["batch"] = batch
    return batch


def evidence_base(root, date=None):
    if ACTIVE["candidate"] == "1":
        return os.path.join(root, "evidence", date or today())  # historical layout, read as it is
    return os.path.join(batches_dir(root), current_batch(root))


def identity_fields():
    ident = CANDIDATES[ACTIVE["candidate"]]
    fields = {"candidate": ACTIVE["candidate"], "zip_sha256": ident["sha256"]}
    if ACTIVE["candidate"] in BATCHED:
        if ACTIVE["batch"] is None:
            # Never stamp "batch": null; callers resolve the batch (current_batch) first.
            raise HarnessError("batch_not_bound")
        fields["batch"] = ACTIVE["batch"]
    return fields


def task_dir(root, task, date=None):
    if task not in TASKS + ("W0",):
        raise HarnessError("unknown_task")
    path = os.path.join(evidence_base(root, date), task)
    os.makedirs(path, exist_ok=True)
    return path


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def write_new(base, prefix, text):
    """Create <prefix>-<utc>-<n>.json exclusively and never overwrite: two writes can get the same
    timestamp (coarse Windows clock), so n counts up until the name is free. Names sort in order."""
    when = stamp()
    for n in range(1000):
        path = os.path.join(base, "%s-%s-%03d.json" % (prefix, when, n))
        try:
            with open(path, "x", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
            return path
        except FileExistsError:
            continue
    raise HarnessError("could_not_create_unique_evidence_file")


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
    return find_leaks(_mask_identity(body))


def _mask_identity(obj):
    """Published candidate hashes and build commits are public identity, not secrets: mask exact
    matches only. (A local HEAD SHA stays exempt only as W0's top-level git_sha, see above.)"""
    known = {v for c in CANDIDATES.values() for v in (c["sha256"], c["build_commit"])}
    if isinstance(obj, dict):
        return {k: (None if isinstance(v, str) and v in known else _mask_identity(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [None if isinstance(v, str) and v in known else _mask_identity(v) for v in obj]
    return obj


# Real-credential / private-data shapes in TEXT logs (W1 output etc.). Deliberately specific so
# ordinary test output is not flagged; JSON evidence is scanned by find_leaks as before.
TEXT_LEAK_RES = (
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{40,}")),
    ("aws_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----\s*[A-Za-z0-9+/=]{40,}")),
    ("bearer_token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{24,}")),
    ("cookie_header", re.compile(r"(?im)^\s*(set-)?cookie\s*:\s*\S+=")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@(?!example\.(?:com|org|net)\b|users\.noreply\.github\.com\b)"
                        r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("windows_user_path", re.compile(r"(?i)\b[a-z]:[\\/]+users[\\/]+(?!<)[^\\/\s<>\"']+")),
    ("chat_url_path", re.compile(r"(?i)https?://(?:chatgpt\.com|muse\.ai)/[^\s\"'<>)]+")),
)


def find_text_leaks(text):
    return sorted({name for name, rx in TEXT_LEAK_RES if rx.search(text or "")})


def redact_paths(text, root=None):
    """Replace the operator's home, acceptance root and repository paths before storing a log."""
    out = text or ""
    for path, label in ((root, "<root>"), (REPO, "<repo>"), (os.path.expanduser("~"), "<home>")):
        if path:
            for variant in {os.path.abspath(path), os.path.abspath(path).replace("\\", "/")}:
                out = re.sub(re.escape(variant), label, out, flags=re.I)
    # Any remaining user directory, including 8.3 short names (C:\Users\RUNNER~1\...) that
    # %TEMP% often uses: the account name is private.
    return re.sub(r"(?i)\b([a-z]:[\\/]+users[\\/]+)(?!<)[^\\/\s<>\"']+", r"\1<user>", out)


def write_result(root, task, status, checks=None, notes="", simulate=False, date=None):
    """result.json is the LATEST attempt; every attempt is also kept as attempt-<utc>.json."""
    if status not in STATUSES:
        raise HarnessError("bad_status")
    if not simulate:
        require_current_candidate()
    label = environment_label(simulate)
    base = task_dir(root, task, date)
    body = dict({"task": task, "status": status, "environment": label,
                 "recorded_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                 "checks": checks or {}, "notes": str(notes)}, **identity_fields())
    leaks = find_evidence_leaks(body, w0_result=task == "W0")
    if leaks:
        raise HarnessError("evidence_leak")
    text = json.dumps(body, indent=2, sort_keys=True)
    write_new(base, "attempt", text)
    path = os.path.join(base, "result.json")
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    return path


def load_results(root, date=None):
    base = evidence_base(root, date)
    out = {}
    for task in ("W0",) + TASKS:
        path = os.path.join(base, task, "result.json")
        try:
            with open(path, "r", encoding="utf-8") as handle:
                out[task] = json.load(handle)
        except (OSError, ValueError):
            out[task] = None
    return out


def verdict(results, identity=None, leaks=(), tasks=None):
    """ACCEPTED only when W0 and every required task (W1-W16 for candidates 5 to 8, W1-W15 for
    candidate 4, W1-W14 before)
    is a PASS recorded on Windows, every result carries the expected candidate identity (and
    batch), and the evidence scan is clean."""
    rows, accepted = [], True
    if tasks is None:
        tasks = tasks_for(identity.get("candidate") if identity else ACTIVE["candidate"])
    for task in ("W0",) + tuple(tasks):
        r = results.get(task)
        if r is None:
            status = "NOT_RUN"
        elif r.get("environment") != "windows_real_chrome":
            status = "NOT_WINDOWS"
        elif identity is not None and "batch" in identity and r.get("batch") is None and \
                all(r.get(k) == v for k, v in identity.items() if k != "batch"):
            # Written before the batch-binding fix ("batch": null): kept as history, never a PASS.
            status = "UNBOUND_BATCH_RERUN"
        elif identity is not None and any(r.get(k) != v for k, v in identity.items()):
            status = "WRONG_CANDIDATE_OR_BATCH"
        else:
            status = r.get("status", "NOT_RUN")
        accepted &= status == "PASS"
        rows.append((task, status))
    if leaks:
        accepted = False
        rows.append(("evidence_scan", "LEAKS"))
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


def _git_ok(*args):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    try:
        return subprocess.run(["git", "-C", REPO, *args], capture_output=True, env=env, timeout=60).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def candidate_check_keys(candidate=None):
    cand = candidate or ACTIVE["candidate"]
    return (["candidate%s_zip_sha256_ok" % cand] +
            ["candidate%s_zip_unchanged" % c for c in sorted(CANDIDATES) if c < cand] +
            ["build_commit_in_history", "package_unchanged_since_build"])


def candidate_checks():
    """W0 identity facts: this candidate's ZIP, every earlier candidate ZIP untouched, the build
    commit is in history and the package paths are unchanged since it."""
    cand = ACTIVE["candidate"]
    out = {}
    for c in sorted(CANDIDATES):
        if c > cand:
            continue
        key = "candidate%s_zip_sha256_ok" % c if c == cand else "candidate%s_zip_unchanged" % c
        try:
            out[key] = hash_file(os.path.join(REPO, "candidate", "rc15", CANDIDATES[c]["zip"])) == \
                CANDIDATES[c]["sha256"]
        except OSError:
            out[key] = False
    build = CANDIDATES[cand]["build_commit"]
    out["build_commit_in_history"] = _git_ok("merge-base", "--is-ancestor", build, "HEAD")
    out["package_unchanged_since_build"] = out["build_commit_in_history"] and _git_ok(
        "diff", "--quiet", build, "HEAD", "--", *PACKAGE_PATHS)
    return out


def cmd_env(args):
    require_current_candidate()
    if ACTIVE["batch"] is None:
        new_batch(args.root)  # a fresh acceptance batch; --batch <id> re-runs W0 inside an existing one
    else:
        current_batch(args.root)
    info = {"platform": sys.platform, "python": sys.version.split()[0],
            "git_sha": local_commit("HEAD") or "unavailable", "candidate": ACTIVE["candidate"],
            "batch": ACTIVE["batch"]}
    info.update(candidate_checks())
    for name, cmd in (("node", ["node", "--version"]), ("npm", ["npm", "--version"]),
                      ("git_branch", ["git", "-C", REPO, "branch", "--show-current"]),
                      ("git_dirty", ["git", "-C", REPO, "status", "--porcelain"])):
        try:
            code, out = run(cmd, timeout=60)
            info[name] = (out.strip() if name != "git_dirty" else bool(out.strip())) if code == 0 else "unavailable"
        except (OSError, subprocess.TimeoutExpired):
            info[name] = "unavailable"
    info["pinned_mcp"] = PINNED_MCP
    ok = (sys.platform == "win32" and not args.simulate and info["git_dirty"] is False
          and info["git_sha"] != "unavailable"
          and all(info[k] is True for k in candidate_check_keys()))
    status = "PASS" if ok else "FAIL"
    path = write_result(args.root, "W0", status, info, "environment report", args.simulate)
    print(json.dumps({"W0": status, "batch": ACTIVE["batch"], "file": path}))
    return 0 if status == "PASS" else 1


def cmd_batch(args):
    """Print the current batch id and directory (for PowerShell: ConvertFrom-Json)."""
    batch = current_batch(args.root)
    print(json.dumps({"batch": batch, "dir": os.path.join(batches_dir(args.root), batch),
                      "candidate": ACTIVE["candidate"], "zip_sha256": CANDIDATES[ACTIVE["candidate"]]["sha256"]}))
    return 0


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
        handle.write(redact_paths(text, root))
    return name


def cmd_w1(args):
    code, out = run([sys.executable, os.path.join(REPO, "tests", "run_tests.py"), "--suite", "core"], REPO)
    counts = parse_unittest_counts(out)
    checks = {"core_suite_exit": code, "counts": counts, "core_failing_tests": failing_tests(out),
              "core_log": save_log(args.root, "W1", "w1-core-output.txt", out)}
    ok = code == 0 and counts and counts["failures"] == 0 and counts["errors"] == 0
    if args.dist:
        dcode, dout = run([sys.executable, os.path.join(REPO, "tests", "build_dist.py"), "--out",
                           os.path.join(work_dir(args.root), "dist-%s" % current_batch(args.root)), "--verify"], REPO)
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
    if find_evidence_leaks(report):
        write_result(root, task, "FAIL", {"reason": "evidence_leak"}, "", simulate)
        return "FAIL", {"reason": "evidence_leak"}
    write_new(task_path, "evidence", json.dumps(report, indent=2, sort_keys=True))
    status, checks = evaluate_diagnosis(task, report, expect_host_signal)
    sw = report.get("checks", {}).get("service_worker", {})
    readiness = report.get("checks", {}).get("readiness", {})
    checks = dict(checks, worker_state=sw.get("worker_state"),
                  readiness_polls=readiness.get("polls"),
                  first_listed_after_seconds=readiness.get("first_listed_after_seconds"),
                  page_kinds=report.get("checks", {}).get("pages", {}).get("page_kinds"))
    if task == "W4":
        # 4a / 4b are attempts; only w4-gate writes W4's result.json.
        store_attempt(root, "W4", "w4-%s" % W4_PHASE[expect_host_signal], status, checks, simulate)
        return status, checks
    write_result(root, task, status, checks, notes, simulate)
    return status, checks


W4_PHASE = {"native_host_not_registered": "4a", "native_host_connected": "4b", None: "unknown",
            "native_host_disconnected": "unknown"}


def store_attempt(root, task, kind, status, result, simulate=False):
    """One attempt record (never overwritten) for gated tasks."""
    if not simulate:
        require_current_candidate()
    base = task_dir(root, task)  # resolves and binds the batch before identity_fields()
    body = dict({"kind": kind, "status": status, "environment": environment_label(simulate),
                 "recorded_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                 "result": result}, **identity_fields())
    if find_evidence_leaks(body):
        raise HarnessError("evidence_leak")
    return write_new(base, kind, json.dumps(body, indent=2, sort_keys=True))


def load_attempts(root, task, prefix):
    """All attempts of one kind, oldest first."""
    base = task_dir(root, task)
    out = []
    for name in sorted(os.listdir(base)):
        if name.startswith(prefix + "-") and name.endswith(".json"):
            with open(os.path.join(base, name), encoding="utf-8") as handle:
                out.append(json.load(handle))
    return out


# ---- P0-A breaker checks ("c2" = introduced in candidate 2; same extension 1.0.3 in candidate 3) ------------------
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


MAX_ATTEMPTS = {"w4-4a": 2, "w4-4b": 2}   # task book: one recovery re-run
MAX_C2_ATTEMPTS = 3


def load_c2(root):
    """Latest stored result per candidate-2 check in this batch's W4 directory."""
    return {name: attempts[-1] for name in C2_CHECKS
            for attempts in [load_attempts(root, "W4", "c2-" + name)] if attempts}


def store_c2(root, name, status, checks, simulate=False):
    return store_attempt(root, "W4", "c2-" + name, status, dict(checks), simulate)


def evaluate_w4_gate(attempts, identity):
    """Pure. ``attempts``: kind -> list of attempt bodies (oldest first). W4 passes only when the
    latest 4a and 4b passed (their criteria include the reconnect bound), every c2 check's latest
    attempt passed, attempt limits hold, and everything is Windows evidence of this one batch."""
    problems, history = [], {}
    kinds = [("w4-4a", MAX_ATTEMPTS["w4-4a"]), ("w4-4b", MAX_ATTEMPTS["w4-4b"])] + \
        [("c2-" + c, MAX_C2_ATTEMPTS) for c in C2_CHECKS]
    for kind, limit in kinds:
        runs = attempts.get(kind) or []
        history[kind] = [r.get("status") for r in runs]
        if not runs:
            problems.append("missing:" + kind)
            continue
        if len(runs) > limit:
            problems.append("too_many_attempts:" + kind)
        if runs[-1].get("status") != "PASS":
            problems.append("not_passed:" + kind)
        for r in runs:
            if r.get("environment") != "windows_real_chrome":
                problems.append("not_windows:" + kind)
                break
            if any(r.get(k) != v for k, v in identity.items()):
                problems.append("other_candidate_or_batch:" + kind)
                break
    b4 = (attempts.get("w4-4b") or [{}])[-1].get("result", {})
    if attempts.get("w4-4b") and b4.get("host_signal") != "native_host_connected":
        problems.append("4b_not_connected")
    return ("PASS" if not problems else "FAIL"), {"problems": problems, "history": history}


def cmd_w4_gate(args):
    """W4 PASS only from 4a + 4b + all five c2 checks of this batch on Windows."""
    attempts = {"w4-4a": load_attempts(args.root, "W4", "w4-4a"), "w4-4b": load_attempts(args.root, "W4", "w4-4b")}
    for c in C2_CHECKS:
        attempts["c2-" + c] = load_attempts(args.root, "W4", "c2-" + c)
    status, checks = evaluate_w4_gate(attempts, identity_fields())
    write_result(args.root, "W4", status, checks, "W4 gate", args.simulate)
    print(json.dumps({"W4": status, "checks": checks}))
    return 0 if status == "PASS" else 1


# ---- persistent session: ONE MCP server, ONE MCP-launched Chrome, many observations -------
SESSION_MAX_MINUTES = 480          # S2 serves W5-W14 incl. W12 + W14 (2 h side by side); hard upper bound
W3_MAX_ATTEMPTS = 3
WAKE_HINT = ("worker not listed. In THIS test window open chrome://extensions, press the reload "
             "icon on 'Agent Relay Browser Adapter' (fires onInstalled, which starts the worker), "
             "then type w3 again. Refreshing a chat page does not wake it: content.js only "
             "messages the worker when a reply completes.")
SESSION_HELP = ("commands: w3 | w4 <native_host_not_registered|native_host_connected> | w5 | pages | "
                "c2 <breaker_open|still_quiet|breaker_kept|breaker_reset|link_confirmed> | "
                "soak <hours> <interval_s> | w6 <chatgpt|muse> <minutes> <samples.jsonl> | "
                "browser <w9-before|w9-after-mcp-restart|check> | reset | status | quit")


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
    if name == "browser":
        if not state.get("connect"):
            return {"refused": "browser_snapshot_needs_connect_session"}
        if len(words) != 2 or words[1] not in W9_SESSION_LABELS + ("check",):
            return {"error": "usage", "help": SESSION_HELP, "labels": list(W9_SESSION_LABELS) + ["check"]}
        return browser_snapshot(args, words[1], session=session)
    if name == "reset":
        # Operator action after the controlled browser was restarted (W8e): close the circuit; the
        # next call re-verifies the NEW browser before any MCP connects to it.
        session.reset()
        pages = _session_pages(session, ext)
        return {"session_state": session.state, "pages": pages}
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
    connect = getattr(args, "connect", False)
    if connect and (args.extension_dir or args.headed):
        # The extension and the window belong to the controlled browser (browser-start), not to MCP.
        print(json.dumps({"session": "unavailable", "reason": "connect_session_takes_no_browser_options"}))
        return 2
    try:
        if connect:
            # W9 option A: attach to the controlled browser started by `browser-start`. Its lifetime
            # is not ours: ending, killing or restarting this MCP never closes it.
            session = factory(args.node, args.entry, browser_profile=args.profile)
        else:
            session = factory(args.node, args.entry, extra_flags=extra, dedicated_profile=args.profile,
                              headless=not args.headed)
        session.start()
    except DevToolsUnavailable as error:
        print(json.dumps({"session": "unavailable", "reason": error.reason}))
        return 2
    stop = threading.Event()
    state = {"args": args, "session": session, "w3_attempts": 0, "commands": 0, "connect": connect,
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
        # Launch mode: upstream closes the Chrome it launched when its stdin ends. Connect mode: only
        # the MCP process ends; the controlled browser keeps running until `browser-stop`.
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


# Extension identity for candidates 2 and 3 (P0-A: bounded reconnects need chrome.storage.session).
# Extension version per candidate (candidate 4: user authorization popup, 1.0.4;
# candidate 5: grant lifecycle and live chat identity, 1.0.5).
# candidate 6: review fixes A-E, 1.0.6; candidate 7: one consumption of a final reply, run.py advance, 1.0.7;
# candidate 8: project-wide recovery gate and recovery integrity, 1.0.8
EXTENSION_VERSION_BY_CANDIDATE = {"2": "1.0.3", "3": "1.0.3", "4": "1.0.4", "5": "1.0.5", "6": "1.0.6",
                                  "7": "1.0.7", "8": "1.0.8"}
EXPECTED_EXTENSION_VERSION = EXTENSION_VERSION_BY_CANDIDATE[CURRENT_CANDIDATE]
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
    if manifest.get("version") != EXTENSION_VERSION_BY_CANDIDATE.get(ACTIVE["candidate"], EXPECTED_EXTENSION_VERSION):
        problems.append("extension_version_is_%s" % str(manifest.get("version"))[:20])
    if tuple(sorted(manifest.get("permissions") or [])) != EXPECTED_EXTENSION_PERMISSIONS:
        problems.append("extension_permissions_differ")
    if tuple(sorted(manifest.get("host_permissions") or [])) != EXPECTED_HOST_PERMISSIONS:
        problems.append("ext_host_permissions_differ")
    if zip_path:
        with zipfile.ZipFile(zip_path) as zf:
            if zf.read("transport/extension/manifest.json") != raw:
                problems.append("ext_manifest_not_candidate")
    return problems


def cmd_ident(args):
    ident = CANDIDATES[ACTIVE["candidate"]]
    try:
        zip_ok = hash_file(args.zip) == ident["sha256"]
    except OSError:
        zip_ok = False
    if not zip_ok:
        raise HarnessError("zip_is_not_candidate_%s" % ACTIVE["candidate"])
    if args.host_name is None:
        args.host_name = ident["host_name"]
    if args.host_name != ident["host_name"]:
        raise HarnessError("host_name_is_not_candidate_%s" % ACTIVE["candidate"])
    result = check_installed_identity(args.install_dir, args.zip, args.host_name)
    ext_problems = check_extension_identity(os.path.join(args.install_dir, "transport", "extension"))
    if getattr(args, "ext_dir", None):
        # The copy Chrome actually loads ($Ext, made by make_test_extension.py).
        ext_problems += ["loaded:" + p for p in check_extension_identity(args.ext_dir, args.zip)]
    checks = dict(result, install_dir_not_rc14=(
        os.path.normcase(os.path.abspath(args.install_dir)) != os.path.normcase(
            os.path.abspath(os.path.join(os.path.expanduser("~"), "agent-relay-skill")))),
        extension_identity_problems=ext_problems,
        extension_expected={"version": EXTENSION_VERSION_BY_CANDIDATE.get(ACTIVE["candidate"]),
                            "permissions": list(EXPECTED_EXTENSION_PERMISSIONS)})
    ok = result["ok"] and checks["install_dir_not_rc14"] and not ext_problems
    label = environment_label(args.simulate)
    base = task_dir(args.root, "W0")  # binds the batch first
    body = dict({"environment": label, "identity": "PASS" if ok else "FAIL", "checks": checks}, **identity_fields())
    if find_evidence_leaks(body):
        raise HarnessError("evidence_leak")
    write_new(base, "identity", json.dumps(body, indent=2, sort_keys=True))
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


# ---- controlled test browser (W9 option A) ------------------------------------------------
W9_SESSION_LABELS = ("w9-before", "w9-after-mcp-restart")   # need a live MCP: session `browser`
W9_CLI_LABELS = ("w9-mcp-killed", "w9-after-relay")          # MCP must stay down: `browser-status`
W9_ORDER = ("w9-before", "w9-mcp-killed", "w9-after-relay", "w9-after-mcp-restart")
W9_ROUNDS = 6


def _browser():
    import devtools_browser
    return devtools_browser


def _platform(args):
    return getattr(args, "browser_platform", None) or _browser().default_platform()


def _probe(args):
    return getattr(args, "browser_probe", None) or _browser()._probe_json_version


def _last_json(text):
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                continue
    return None


def ledger_facts(skill_root, runner=None):
    """Numbers only, from the INSTALLED candidate's own file_log (verify + uncertain)."""
    runner = runner or run
    script = os.path.join(skill_root, "orchestrator", "file_log.py")
    log = os.path.join(skill_root, "orchestrator", "state", "discussion.jsonl")
    if not os.path.isfile(script):
        raise HarnessError("skill_root_has_no_orchestrator_file_log")
    code, out = runner([sys.executable, script, "verify", "--log", log], timeout=120)
    verified = _last_json(out) or {}
    code_u, out_u = runner([sys.executable, script, "uncertain", "--log", log], timeout=120)
    uncertain = _last_json(out_u) or {}
    return {"ledger_ok": code == 0 and verified.get("ok") is True,
            "ledger_records": verified.get("records"),
            "ledger_problems": len(verified.get("problems") or []),
            "uncertain": len(uncertain.get("uncertain") or []) if code_u == 0 else None}


def browser_snapshot(args, label, session=None):
    """Store one W9 browser snapshot: verified identity (digests only), who is attached, and with
    --skill-root the ledger numbers. From the session it first makes an observe-only call, which
    (re)connects MCP to the SAME verified browser; from the CLI it never starts MCP."""
    from devtools_session import DevToolsUnavailable
    b = _browser()
    platform = _platform(args)
    result = {"label": label, "source": "session" if session is not None else "cli"}
    if session is not None:
        pages = _session_pages(session, args.extension_id)
        result["page_kinds"] = pages.get("page_kinds")
        result["session_spawns"] = session.spawns
        result["session_state"] = session.state
    try:
        lease = b.verify(args.profile, platform, _probe(args))
    except DevToolsUnavailable as error:
        result.update(verified=False, reason=error.reason)
    else:
        result.update(verified=True, identity=b.public_identity(lease),
                      **b.attachment(lease, platform))
    if getattr(args, "skill_root", None):
        result["ledger"] = ledger_facts(args.skill_root, getattr(args, "ledger_runner", None))
    status = "PASS" if result["verified"] else "FAIL"
    store_attempt(args.root, "W9", "browser-" + label, status, result, args.simulate)
    return {"browser": label, "status": status, "result": result}


def cmd_browser_start(args):
    """Start the controlled test browser (detached; independent of every MCP process)."""
    from devtools_session import DevToolsUnavailable
    b = _browser()
    try:
        lease = b.start(args.chrome, args.profile, headless=args.headless, platform=_platform(args),
                        no_sandbox=getattr(args, "no_sandbox", False))
    except DevToolsUnavailable as error:
        print(json.dumps({"browser": "refused", "reason": error.reason}))
        return 2
    print(json.dumps({"browser": "started", "identity": b.public_identity(lease)}, sort_keys=True))
    return 0


def cmd_browser_status(args):
    if args.label in W9_SESSION_LABELS:
        raise HarnessError("label_needs_the_session_browser_command:" + args.label)
    out = browser_snapshot(args, args.label)
    print(json.dumps(out, sort_keys=True))
    return 0 if out["status"] == "PASS" else 1


def cmd_browser_stop(args):
    """Separate cleanup step: ends ONLY the verified browser of this profile's lease."""
    from devtools_session import DevToolsUnavailable
    try:
        out = _browser().stop(args.profile, _platform(args), probe=_probe(args))
    except DevToolsUnavailable as error:
        print(json.dumps({"browser": "refused", "reason": error.reason}))
        return 2
    print(json.dumps(dict(out, browser="stop"), sort_keys=True))
    return 0


def cmd_mcp_kill(args):
    """W9 step 6: force-kill exactly the MCP (node) processes attached to THIS verified browser's
    debug port. The browser, the Native Host and every other node/MCP process are untouched."""
    from devtools_session import DevToolsUnavailable
    b = _browser()
    platform = _platform(args)
    try:
        lease = b.verify(args.profile, platform, _probe(args))
    except DevToolsUnavailable as error:
        print(json.dumps({"mcp_kill": "refused", "reason": error.reason}))
        return 2
    victims = [pid for pid, name in platform.devtools_clients(lease["port"])
               if pid != lease["pid"] and name.startswith("node")]
    for pid in victims:
        platform.terminate(pid, force=True)
    result = {"killed": len(victims), "browser_pid": lease["pid"]}
    store_attempt(args.root, "W9", "mcp-kill", "PASS" if victims else "FAIL", result, args.simulate)
    print(json.dumps(dict(result, mcp_kill="done" if victims else "no_mcp_attached")))
    return 0 if victims else 1


def evaluate_w9(snaps, kills, identity, sent, replied):
    """Pure. ``snaps``: label -> attempts (oldest first); the latest of each label is judged."""
    problems, unverified = [], {}
    latest = {}
    for label in W9_ORDER:
        runs = snaps.get(label) or []
        if not runs:
            problems.append("missing:" + label)
            continue
        snap = latest[label] = runs[-1]
        res = snap.get("result") or {}
        if snap.get("environment") != "windows_real_chrome":
            problems.append("not_windows:" + label)
        if any(snap.get(k) != v for k, v in identity.items()):
            problems.append("other_candidate_or_batch:" + label)
        want = "session" if label in W9_SESSION_LABELS else "cli"
        if res.get("source") != want:
            problems.append("wrong_source:" + label)
        if not res.get("verified"):
            problems.append("browser_not_verified:" + label)
            unverified[label] = res.get("reason")
        elif res.get("browser_processes") != 1:
            problems.append("browser_count_not_1:" + label)
        led = res.get("ledger")
        if not isinstance(led, dict):
            problems.append("no_ledger:" + label)
        elif not led.get("ledger_ok") or led.get("uncertain") != 0:
            problems.append("ledger_not_clean:" + label)
    if problems and len(latest) < len(W9_ORDER):
        return "FAIL", {"problems": problems, "unverified": unverified}
    res = {k: v.get("result") or {} for k, v in latest.items()}
    times = [latest[k].get("recorded_utc", "") for k in W9_ORDER]
    if times != sorted(times):
        problems.append("snapshots_out_of_order")
    ident = [tuple((res[k].get("identity") or {}).get(f) for f in
                   ("pid", "create_digest", "session_digest", "chrome_sha256_12", "port")) for k in W9_ORDER]
    if len(set(ident)) != 1:
        problems.append("browser_identity_changed")
    if (res["w9-before"].get("mcp_clients") or 0) < 1:
        problems.append("mcp_not_attached_before")
    for label in W9_CLI_LABELS:
        if res[label].get("mcp_clients") != 0:
            problems.append("mcp_attached:" + label)
    if res["w9-after-mcp-restart"].get("mcp_clients") != 1:
        problems.append("mcp_not_reattached_once")
    if (res["w9-after-mcp-restart"].get("session_spawns") or 0) <= (res["w9-before"].get("session_spawns") or 0):
        problems.append("mcp_not_restarted")
    web = lambda k: ((res[k].get("page_kinds") or {}).get("web_page") or 0)  # noqa: E731
    if web("w9-after-mcp-restart") < max(web("w9-before"), 2):
        problems.append("test_tabs_not_kept")
    records = lambda k: (res[k].get("ledger") or {}).get("ledger_records")  # noqa: E731
    if None not in (records("w9-mcp-killed"), records("w9-after-relay")) and \
            records("w9-after-relay") <= records("w9-mcp-killed"):
        problems.append("relay_stalled_while_mcp_down")
    if records("w9-after-relay") != records("w9-after-mcp-restart"):
        problems.append("ledger_changed_by_mcp_restart")
    good_kills = [k for k in kills if k.get("status") == "PASS" and k.get("environment") == "windows_real_chrome"
                  and latest["w9-before"].get("recorded_utc", "") < k.get("recorded_utc", "")
                  < latest["w9-mcp-killed"].get("recorded_utc", "")]
    if not good_kills:
        problems.append("mcp_kill_missing")
    if (sent, replied) != (W9_ROUNDS, W9_ROUNDS):
        problems.append("relay_not_6_sent_6_replied")
    return ("PASS" if not problems else "FAIL"), {"problems": problems, "unverified": unverified,
                                                  "sent": sent, "replied": replied,
                                                  "browser": res["w9-before"].get("identity"),
                                                  "ledger_records": [records(k) for k in W9_ORDER]}


def cmd_w9_gate(args):
    """W9 PASS only from the four snapshots + the precise MCP kill of this batch, and 6/6."""
    snaps = {label: load_attempts(args.root, "W9", "browser-" + label) for label in W9_ORDER}
    kills = load_attempts(args.root, "W9", "mcp-kill")
    status, checks = evaluate_w9(snaps, kills, identity_fields(), args.sent, args.replied)
    write_result(args.root, "W9", status, checks, "controlled browser + MCP connect mode", args.simulate)
    print(json.dumps({"W9": status, "checks": checks}, sort_keys=True))
    return 0 if status == "PASS" else 1


def cmd_browser_smoke(args):
    """W2 addition: controlled-browser lifecycle on a THROWAWAY profile this command creates and
    deletes (never $Root\\profile): start, connect, kill MCP, same browser, reconnect, quit, stop."""
    import shutil
    import time as _time
    from devtools_session import DevToolsSession, DevToolsUnavailable, create_dedicated_profile
    b = _browser()
    environment_label(args.simulate)
    platform = _platform(args)
    work = os.path.join(work_dir(args.root), "smoke-" + stamp())
    profile = create_dedicated_profile(os.path.join(work, "profile"))
    steps, lease, ok = {}, None, False
    factory = getattr(args, "session_factory", None) or DevToolsSession
    try:
        lease = b.start(args.chrome, profile, headless=True, platform=platform,
                        no_sandbox=getattr(args, "no_sandbox", False))
        ident = lambda: b.public_identity(b.verify(profile, platform, _probe(args)))  # noqa: E731
        first = ident()
        s = factory(args.node, args.entry, browser_profile=profile, timeout=60)
        s.start()
        steps["connect_pages"] = s.call("list_pages")["is_error"] is False
        steps["attached_before"] = b.attachment(lease, platform)
        s._client.proc.kill()
        s._client.proc.wait(timeout=30)
        _time.sleep(3)
        steps["same_browser_after_kill"] = ident() == first
        steps["attached_after_kill"] = b.attachment(lease, platform)
        steps["reconnect_pages"] = s.call("list_pages")["is_error"] is False
        steps["spawns"] = s.spawns
        steps["attached_after_reconnect"] = b.attachment(lease, platform)
        s.close()
        _time.sleep(2)
        steps["same_browser_after_quit"] = ident() == first
        steps["stop"] = b.stop(profile, platform, probe=_probe(args)).get("stopped")
        ok = (steps["connect_pages"] and steps["reconnect_pages"] and steps["same_browser_after_kill"]
              and steps["same_browser_after_quit"] and steps["stop"] is True and steps["spawns"] == 2
              and steps["attached_before"]["mcp_clients"] == 1
              and steps["attached_after_kill"]["mcp_clients"] == 0
              and steps["attached_after_reconnect"] == {"mcp_clients": 1, "devtools_clients": 1,
                                                       "browser_processes": 1})
    except (DevToolsUnavailable, OSError, subprocess.SubprocessError) as error:
        steps["error"] = getattr(error, "reason", type(error).__name__)
    finally:
        if lease is not None and steps.get("stop") is not True:
            try:
                b.stop(profile, platform, probe=_probe(args))
            except DevToolsUnavailable:
                pass
        shutil.rmtree(work, ignore_errors=True)  # created by this run only
    store_attempt(args.root, "W2", "browser-smoke", "PASS" if ok else "FAIL", steps, args.simulate)
    print(json.dumps({"browser_smoke": "PASS" if ok else "FAIL", "steps": steps}, sort_keys=True))
    return 0 if ok else 1


GATED_TASKS = {"W0": "env", "W1": "w1", "W4": "w4-gate", "W7": "leakscan", "W9": "w9-gate"}


def cmd_record(args):
    if args.task in GATED_TASKS and args.status == "PASS":
        raise HarnessError("pass_for_%s_only_via_%s" % (args.task, GATED_TASKS[args.task]))
    path = write_result(args.root, args.task, args.status, {"operator_recorded": True},
                        args.note, args.simulate)
    print(json.dumps({args.task: args.status, "file": path}))
    return 0


TEXT_SUFFIXES = (".txt", ".log", ".md", ".csv")


def scan_evidence(root, date=None):
    """Every file of the batch: JSON (keys and values, incl. .jsonl lines) and text logs."""
    base = evidence_base(root, date)
    bad = []
    for dirpath, _dirs, names in os.walk(base):
        for name in sorted(names):
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, base).replace("\\", "/")
            try:
                with open(path, "r", encoding="utf-8") as handle:
                    text = handle.read()
            except (OSError, UnicodeError):
                bad.append((rel, "unreadable"))
                continue
            if name.endswith(".json"):
                try:
                    docs = [json.loads(text)]
                except ValueError:
                    bad.append((rel, "unreadable"))
                    continue
            elif name.endswith(".jsonl"):
                try:
                    docs = [json.loads(line) for line in text.splitlines() if line.strip()]
                except ValueError:
                    bad.append((rel, "unreadable"))
                    continue
            elif name.endswith(TEXT_SUFFIXES) or name == "CURRENT":
                bad.extend((rel, kind) for kind in find_text_leaks(text))
                continue
            else:
                bad.append((rel, "unexpected_file_type"))
                continue
            w0 = rel.startswith("W0/")
            for doc in docs:
                bad.extend((rel, kind) for _, kind in find_evidence_leaks(doc, w0_result=w0))
    return bad


def cmd_leakscan(args):
    """W7: full scan of the batch (all JSON, JSONL and text logs). Run it LAST, after W12/W14."""
    bad = scan_evidence(args.root, args.date)
    print(json.dumps({"leaks": bad}))
    if ACTIVE["candidate"] == CURRENT_CANDIDATE and (args.simulate or sys.platform == "win32"):
        # W7 is recorded from the scan itself (never typed in); off Windows nothing is recorded.
        write_result(args.root, "W7", "FAIL" if bad else "PASS",
                     {"files_with_findings": len({f for f, _ in bad}), "finding_kinds": sorted({k for _, k in bad})},
                     "full evidence scan", args.simulate)
    return 1 if bad else 0


def cmd_verdict(args):
    """Re-scans the whole batch, then requires W0 and every required task PASS with this candidate identity."""
    leaks = scan_evidence(args.root, args.date)
    identity = identity_fields() if ACTIVE["candidate"] in BATCHED else None
    overall, rows = verdict(load_results(args.root, args.date), identity, leaks)
    print(json.dumps({"overall": overall, "candidate": ACTIVE["candidate"], "batch": ACTIVE.get("batch"),
                      "tasks": dict(rows), "leaks": leaks[:20]}, indent=2))
    return 0 if overall == "ACCEPTED" else 1


SECOND_BROWSER_COMMANDS = ("diagnose", "soak", "w6-run")


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", required=True)
    parser.add_argument("--simulate", action="store_true", help="unit tests only; labels results 'simulated'")
    parser.add_argument("--candidate", choices=sorted(CANDIDATES), default=CURRENT_CANDIDATE,
                        help="8 = current acceptance (default); 1-7 = read their historical evidence only")
    parser.add_argument("--batch", default=None, help="batch id, e.g. c8-<UTC> (default: evidence/c<N>/CURRENT)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("env", help="W0; starts a new candidate-2 batch unless --batch is given").set_defaults(fn=cmd_env)
    sub.add_parser("batch", help="print the current batch id and directory").set_defaults(fn=cmd_batch)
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
    p.add_argument("--connect", action="store_true",
                   help="attach to the controlled browser of --profile (browser-start); required for candidates 2 and 3")
    p.set_defaults(fn=cmd_session)
    p = sub.add_parser("browser-start", help="start the controlled test browser (independent of MCP)")
    p.add_argument("--chrome", required=True, help=r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    p.add_argument("--profile", required=True)
    p.add_argument("--headless", action="store_true")
    p.add_argument("--no-sandbox", action="store_true", help="Linux root containers only; ignored on Windows")
    p.set_defaults(fn=cmd_browser_start)
    p = sub.add_parser("browser-status", help="verify the controlled browser; store a W9 snapshot")
    p.add_argument("--profile", required=True)
    p.add_argument("--label", required=True, choices=W9_ORDER + ("check",))
    p.add_argument("--skill-root", default=None, help="installed candidate: adds ledger numbers")
    p.set_defaults(fn=cmd_browser_status)
    p = sub.add_parser("browser-stop", help="separate cleanup: end only the verified controlled browser")
    p.add_argument("--profile", required=True)
    p.set_defaults(fn=cmd_browser_stop)
    p = sub.add_parser("mcp-kill", help="W9: force-kill only the MCP attached to the controlled browser")
    p.add_argument("--profile", required=True)
    p.set_defaults(fn=cmd_mcp_kill)
    p = sub.add_parser("browser-smoke", help="W2: controlled-browser lifecycle on a throwaway profile")
    p.add_argument("--chrome", required=True)
    p.add_argument("--node", required=True)
    p.add_argument("--entry", required=True)
    p.add_argument("--no-sandbox", action="store_true", help="Linux root containers only; ignored on Windows")
    p.set_defaults(fn=cmd_browser_smoke)
    p = sub.add_parser("w9-gate", help="W9 from the four browser snapshots, the MCP kill and 6/6")
    p.add_argument("--sent", type=int, required=True, help="sends confirmed by Native Host receipts")
    p.add_argument("--replied", type=int, required=True, help="real replies confirmed by receipts")
    p.set_defaults(fn=cmd_w9_gate)
    p = sub.add_parser("w4-gate", help="W4 from 4a, 4b and the five c2 breaker checks")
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
    p.add_argument("--host-name", default=None,
                   help="connection name; default: the candidate's own (8: com.agentrelay.host.rc15h, "
                        "7: .rc15g, 6: .rc15f, 5: .rc15e, 4: .rc15d, "
                        "3: .rc15c, 2: .rc15b, 1: .rc15)")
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
        set_context(args.candidate, args.batch)
        if args.candidate in BATCHED and args.cmd in SECOND_BROWSER_COMMANDS and not args.simulate:
            # Each of these launches its own Chrome on the dedicated profile: profile_in_use, or it
            # closes the relay browser when it exits. Candidates 2 and 3 use the persistent `session`.
            raise HarnessError("use_session_for_candidate_%s:%s" % (args.candidate, args.cmd))
        if args.candidate in BATCHED and args.cmd == "session" and not args.connect and not args.simulate:
            # The MCP-launched relay browser dies with MCP (W9). Sessions attach to the controlled
            # browser instead: browser-start first, then session --connect.
            raise HarnessError("candidate_%s_session_needs_connect" % args.candidate)
        return args.fn(args)
    except HarnessError as error:
        print(json.dumps({"refused": str(error)}))
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
