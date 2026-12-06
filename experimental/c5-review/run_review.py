#!/usr/bin/env python3
"""Run the Candidate 5 review tests against Candidate 5 (default) or the proposal.

    python experimental/c5-review/run_review.py              # Candidate 5 as built: reproductions FAIL
    python experimental/c5-review/run_review.py --proposed   # candidate-6-proposal.diff applied to a copy

The proposal is applied to a temporary copy with `git apply`; the repository's
product files are never modified. Not part of CI (on Candidate 5 the
reproductions fail by design). Synthetic data only.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
FILES = ("transport/extension/background.js", "transport/extension/content.js", "transport/extension/popup.js",
         "transport/native_host.py", "transport/adapter.py")


def proposed_copy(tmp):
    for f in FILES:
        os.makedirs(os.path.dirname(os.path.join(tmp, f)), exist_ok=True)
        shutil.copyfile(os.path.join(REPO, f), os.path.join(tmp, f))
    subprocess.run(["git", "apply", os.path.join(HERE, "candidate-6-proposal.diff")], cwd=tmp, check=True)
    return {"BG_SOURCE": os.path.join(tmp, FILES[0]), "CONTENT_SOURCE": os.path.join(tmp, FILES[1]),
            "HOST_SOURCE": os.path.join(tmp, FILES[3]), "ADAPTER_SOURCE": os.path.join(tmp, FILES[4])}


def node_checks(script, env):
    proc = subprocess.run(["node", os.path.join(HERE, script)], capture_output=True, text=True, timeout=300, env=env)
    data = json.loads(proc.stdout[proc.stdout.index("{"):])
    return [(c["name"], c["pass"]) for c in data["checks"]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--proposed", action="store_true")
    args = ap.parse_args()
    tmp = tempfile.mkdtemp(prefix="c5-review-proposal-")
    try:
        extra = proposed_copy(tmp) if args.proposed else {}
        env = dict(os.environ, **extra)
        rows = node_checks("review_bg_harness.js", env)
        for site in ("chatgpt", "muse"):
            rows += node_checks("review_content_harness.js", dict(env, HARNESS_ONLY="identity", HARNESS_SITE=site))
        proc = subprocess.run([sys.executable, "-m", "unittest", "-v", os.path.join(HERE, "test_host_review.py")],
                              capture_output=True, text=True, timeout=900, env=env, cwd=REPO)
        for line in proc.stderr.splitlines():
            if " ... " in line:
                rows.append((line.split(" ")[0], line.rstrip().endswith("ok")))
        for name, ok in rows:
            print("%-4s %s" % ("PASS" if ok else "FAIL", name))
        print("%s: %d/%d pass" % ("proposal" if args.proposed else "candidate 5", sum(ok for _, ok in rows), len(rows)))
        return 0 if all(ok for _, ok in rows) else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
