#!/usr/bin/env python3
"""RC15 candidate 2 (W1): tests must not damage the environment later tests inherit.

Codex's Windows W1 run (Python 3.12.10, Git for Windows 2.55.0) failed three
test_build_dist cases with "missing config value GIT_CONFIG_VALUE_0". The
acceptance environment carries Git command-line config whose value is empty
(GIT_CONFIG_COUNT / GIT_CONFIG_KEY_0 / GIT_CONFIG_VALUE_0=""). An earlier test
wrapped its call in ``patch.dict(os.environ, ...)``; on exit patch.dict clears
os.environ and re-adds every key, and on Windows the empty value did not reach
later child processes while COUNT and KEY_0 did, so every later ``git`` call
failed. The per-batch CI jobs never ran test_e2e_runner and test_build_dist in
one process, so CI did not see it.

This runs the exact test case in a fresh child process that has a synthetic
empty-valued Git config, then asks git for that value. No repository, network
or browser is needed.
"""
import os
import re
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
CASE = "test_e2e_runner.TestFailFast.test_real_ops_captures_non_ascii_stage_output"

CHILD = r"""
import io, os, subprocess, sys, unittest
sys.path.insert(0, sys.argv[1])

def git_exit():
    return subprocess.run(["git", "config", "--get", "rc15.empty"], capture_output=True).returncode

before = git_exit()
encoding_before = os.environ.get("PYTHONIOENCODING")
suite = unittest.defaultTestLoader.loadTestsFromName(sys.argv[2])
result = unittest.TextTestRunner(stream=io.StringIO()).run(suite)
print("RESULT", before, git_exit(), int(result.wasSuccessful()), result.testsRun,
      int(os.environ.get("PYTHONIOENCODING") == encoding_before))
"""


@unittest.skipUnless(shutil.which("git"), "git not available")
class EnvironmentIsolationTests(unittest.TestCase):
    def test_encoding_case_keeps_empty_valued_git_config_for_later_children(self):
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_CONFIG_")}
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="rc15.empty", GIT_CONFIG_VALUE_0="")
        done = subprocess.run([sys.executable, "-c", CHILD, HERE, CASE], capture_output=True,
                              text=True, env=env, timeout=120, cwd=PKG)
        line = [l for l in done.stdout.splitlines() if l.startswith("RESULT ")]
        self.assertTrue(line, done.stdout + done.stderr)
        before, after, ok, ran, encoding_restored = (int(x) for x in line[-1].split()[1:])
        self.assertEqual((before, ran, ok), (0, 1, 1), done.stdout + done.stderr)
        self.assertEqual(after, 0, "git lost the empty-valued command-line config after the test")
        self.assertEqual(encoding_restored, 1)

    def test_no_test_replaces_the_whole_process_environment(self):
        # patch.dict(os.environ, ...) clears and re-adds every variable on exit.
        offenders = []
        for name in sorted(os.listdir(HERE)):
            if name.endswith(".py") and name != os.path.basename(__file__):
                with open(os.path.join(HERE, name), encoding="utf-8") as handle:
                    if re.search(r"patch\.dict\(\s*os\.environ", handle.read()):
                        offenders.append(name)
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
