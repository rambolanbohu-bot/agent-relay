"""Run every RC15 experimental test suite and label what kind of evidence it is.

    python experimental/run_rc15_tests.py [--with-rc14-orphans]

Suites run in separate processes (their test modules share no namespace).
The real-Chrome suite is opt-in through RC15_REAL_* variables (see
rc15-devtools/test_real_cloud_chrome.py) and is reported as SKIPPED, never
as passed, when they are absent. Nothing here proves Windows behaviour.
"""
import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SUITES = (
    ("rc15-devtools (simulated MCP)", HERE / "rc15-devtools"),
    ("windows-handoff harness (simulated)", HERE / "windows-handoff"),
    ("kiro-poc recorder (simulated)", HERE / "kiro-poc"),
)
RC14_ORPHANS = ("test_rc14_rich_editor", "test_adapter_cli_encoding")


def run_unittest(cwd, args):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    done = subprocess.run([sys.executable, "-m", "unittest", *args], cwd=str(cwd),
                          capture_output=True, text=True, env=env, timeout=600)
    tail = (done.stderr or done.stdout).strip().splitlines()
    ran = re.search(r"Ran (\d+) tests?", done.stderr)
    skipped = re.search(r"skipped=(\d+)", done.stderr)
    if done.returncode != 0:  # show WHICH test failed (CI logs otherwise only carry the summary)
        print("\n".join((done.stderr or done.stdout).strip().splitlines()[-80:]), file=sys.stderr)
    return {"code": done.returncode, "ran": int(ran.group(1)) if ran else 0,
            "skipped": int(skipped.group(1)) if skipped else 0,
            "tail": tail[-1] if tail else ""}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-rc14-orphans", action="store_true",
                        help="also run the 2 RC14 test modules missing from "
                             "tests/run_tests.py BATCHES")
    args = parser.parse_args(argv)
    failed = False
    for label, directory in SUITES:
        result = run_unittest(directory, ["discover", "-s", ".", "-p", "test_*.py"])
        failed |= result["code"] != 0
        print("%-40s ran=%-3d skipped=%-2d %s" % (label, result["ran"], result["skipped"],
                                                   "PASS" if result["code"] == 0 else "FAIL"))
    real = all(os.environ.get(k) for k in ("RC15_REAL_NODE", "RC15_REAL_ENTRY",
                                          "RC15_REAL_CHROME", "RC15_REAL_EXT"))
    print("real upstream MCP + cloud Linux headless Chrome:",
          "ENABLED (included above)" if real else "SKIPPED (RC15_REAL_* not set)")
    print("Windows real Chrome: NOT RUN HERE (see experimental/WINDOWS-ACCEPTANCE-TASKS.md)")
    if args.with_rc14_orphans:
        result = run_unittest(ROOT / "tests", list(RC14_ORPHANS))
        failed |= result["code"] != 0
        print("%-40s ran=%-3d %s" % ("RC14 modules outside run_tests batches", result["ran"],
                                     "PASS" if result["code"] == 0 else "FAIL"))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
