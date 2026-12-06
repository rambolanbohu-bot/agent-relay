#!/usr/bin/env python3
"""W1 diagnosis: test_run.TestTwoModes.test_execute_allowed_with_approval_writes_file.

Runs that one test (from a release directory or a source checkout) many times:
  isolated   one after another, nothing else running
  loaded     `--parallel` copies of the test in a loop at the same time, plus
             background load: the release directory's own core batch 3 and 4
             modules that spawn processes and take file locks
             (test_host_integrity, test_host_replay, test_consumption_race,
             test_executor_security), each in a loop until the test copies finish
Every failure's complete unittest output is saved (the test, since candidate 7,
puts the second `execute` call's full stdout, stderr and exit code into its
failure message). Nothing is retried into a pass; counts are reported as measured.

    python repro_w1.py --root <release dir or checkout> --out <dir> [--isolated 100] [--loaded 200]
                       [--parallel 4] [--loaded-seconds 600]
"""
import argparse
import json
import os
import subprocess
import sys
import threading
import time

TEST = "test_run.TestTwoModes.test_execute_allowed_with_approval_writes_file"
LOAD = ["test_host_integrity", "test_host_replay", "test_consumption_race", "test_executor_security"]


def run_test(root, timeout=300):
    t0 = time.time()
    p = subprocess.run([sys.executable, "-X", "utf8", "-m", "unittest", "-v", TEST],
                       cwd=os.path.join(root, "tests"), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    return p.returncode, p.stdout + p.stderr, time.time() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--isolated", type=int, default=100)
    ap.add_argument("--loaded", type=int, default=200)
    ap.add_argument("--parallel", type=int, default=4)
    ap.add_argument("--loaded-seconds", type=int, default=600,
                    help="the loaded phase also runs at least this long (background load stays on)")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    summary = {"platform": sys.platform, "python": sys.version.split()[0], "test": TEST,
               "isolated": {"runs": 0, "failures": 0}, "loaded": {"runs": 0, "failures": 0},
               "failure_files": []}
    lock = threading.Lock()

    def record(phase, code, text, secs):
        with lock:
            summary[phase]["runs"] += 1
            if code != 0:
                summary[phase]["failures"] += 1
                name = "%s-failure-%03d.txt" % (phase, summary[phase]["failures"])
                with open(os.path.join(args.out, name), "w", encoding="utf-8") as f:
                    f.write("exit=%s seconds=%.1f\n%s" % (code, secs, text))
                summary["failure_files"].append(name)

    for _ in range(args.isolated):
        record("isolated", *run_test(args.root))

    stop = threading.Event()
    load_runs = {m: 0 for m in LOAD}

    def background(mod):
        while not stop.is_set():
            subprocess.run([sys.executable, "-X", "utf8", "-m", "unittest", mod], cwd=os.path.join(args.root, "tests"),
                           capture_output=True, timeout=1800)
            load_runs[mod] += 1

    bg = [threading.Thread(target=background, args=(m,), daemon=True) for m in LOAD]
    for t in bg:
        t.start()
    todo = [args.loaded]
    until = time.time() + args.loaded_seconds

    def tester():
        while True:
            with lock:
                if todo[0] <= 0 and time.time() >= until:
                    return
                todo[0] -= 1
            record("loaded", *run_test(args.root))

    ts = [threading.Thread(target=tester) for _ in range(args.parallel)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    stop.set()
    summary["background_module_runs_completed"] = load_runs
    summary["loaded_seconds"] = args.loaded_seconds
    with open(os.path.join(args.out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
