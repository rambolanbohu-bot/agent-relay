"""Run package test modules many times (several copies in parallel, to load the machine on purpose)
and fail on ANY failure or on any traceback text in stdout/stderr. Nothing is hidden or filtered:
the full output of every failing run is printed. Used by CI for the candidate-3 fixes (W13, D19).

--from-zip runs the modules from a candidate ZIP instead of the working tree; with --expect-bad it is
a positive control: it passes only if the OLD code shows the problem (proves the detector works on
this machine, e.g. candidate 2's test_console_encoding printing WinError 10054).

    python experimental/repeat_tests.py --rounds 25 --parallel 3 \
        test_console_encoding test_health_read_only test_executor_supervision
"""
import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import time

TESTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tests")
BAD = re.compile(r"Traceback|WinError 10054|ConnectionResetError|Exception occurred")


def one(module, tests=TESTS):
    started = time.monotonic()
    done = subprocess.run([sys.executable, "-m", "unittest", "-v", module], cwd=tests, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=600,
                          env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    output = (done.stdout or "") + (done.stderr or "")
    ran = re.search(r"Ran (\d+) tests?", output)
    return {"module": module, "code": done.returncode, "ran": int(ran.group(1)) if ran else 0,
            "bad_text": sorted(set(BAD.findall(output))), "seconds": round(time.monotonic() - started, 2),
            "output": output}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("modules", nargs="+")
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument("--parallel", type=int, default=3)
    parser.add_argument("--from-zip", default=None, help="run the modules from this candidate ZIP's tests/")
    parser.add_argument("--expect-bad", action="store_true", help="positive control: require >=1 bad run")
    args = parser.parse_args(argv)
    tests = TESTS
    if args.from_zip:
        import tempfile
        import zipfile
        root = tempfile.mkdtemp(prefix="repeat-zip-")
        zipfile.ZipFile(args.from_zip).extractall(root)
        tests = os.path.join(root, "tests")
    jobs = [m for _ in range(args.rounds) for m in args.modules]
    summary = {m: {"runs": 0, "ok": 0, "failed": 0, "bad_text_runs": 0, "max_seconds": 0.0} for m in args.modules}
    failures = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.parallel) as pool:
        for result in pool.map(lambda m: one(m, tests), jobs):
            row = summary[result["module"]]
            row["runs"] += 1
            row["max_seconds"] = max(row["max_seconds"], result["seconds"])
            if result["code"] == 0 and result["ran"] > 0 and not result["bad_text"]:
                row["ok"] += 1
                continue
            row["failed"] += result["code"] != 0 or result["ran"] == 0
            row["bad_text_runs"] += bool(result["bad_text"])
            failures.append(result)
    if args.expect_bad:
        detected = any(r["bad_text"] or r["code"] != 0 for r in failures)
        print(json.dumps({"positive_control": "DETECTED" if detected else "NOT_DETECTED", "summary": summary,
                          "first_bad_text": failures[0]["bad_text"] if failures else []}, indent=1, sort_keys=True))
        return 0 if detected else 1
    for result in failures[:5]:
        print("=" * 70 + "\nFAILED RUN: %s (exit %d, %s)\n" % (result["module"], result["code"], result["bad_text"])
              + result["output"], file=sys.stderr)
    print(json.dumps({"rounds": args.rounds, "parallel": args.parallel, "summary": summary,
                      "result": "PASS" if not failures else "FAIL"}, indent=1, sort_keys=True))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
