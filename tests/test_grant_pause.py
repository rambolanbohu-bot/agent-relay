#!/usr/bin/env python3
"""RC15 candidate 6: grant lifecycle before the first async call and pause epochs.

Runs tests/grant_pause_harness.js (REAL background.js in a simulated Chrome:
A19-01..08 and E1..E9, ChatGPT and Muse) and tests/pause_content_harness.js
(REAL content.js: P1..P8, once as a ChatGPT page and once as a Muse page).

BG_SOURCE / CONTENT_SOURCE select other copies (tests/test_authorization_controls.py
uses them for the candidate-5 positive control and the mutations). Synthetic data only.
"""
import json
import os
import shutil
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def run_harness(script, env=None):
    node = shutil.which("node")
    proc = subprocess.run([node, os.path.join(HERE, script)], capture_output=True, text=True, timeout=300,
                          env=dict(os.environ, **(env or {})))
    text = proc.stdout
    try:
        data = json.loads(text[text.index("{"):])
    except ValueError:
        return proc.returncode, {"_crash": {"pass": False, "detail": (text + proc.stderr)[-2000:]}}
    return proc.returncode, {c["name"]: c for c in data.get("checks", [])}


class GrantPauseTests(unittest.TestCase):
    def setUp(self):
        if not shutil.which("node"):
            self.skipTest("node not available")

    def assert_all(self, code, checks, prefixes):
        failed = {k: v.get("detail") for k, v in checks.items() if not v.get("pass")}
        self.assertEqual(failed, {}, failed)
        for p in prefixes:
            self.assertTrue(any(k.startswith(p) for k in checks), p)
        self.assertEqual(code, 0)

    def test_background_grant_lifecycle_and_pause_epochs(self):
        code, checks = run_harness("grant_pause_harness.js")
        prefixes = ["A19-0%d_%s" % (i, s) for i in (1, 2, 3, 5, 6, 7, 8) for s in ("chatgpt", "muse")] + \
                   ["A19-04a_", "A19-04b_"] + ["E%d_%s" % (i, s) for i in range(1, 10) for s in ("chatgpt", "muse")]
        self.assert_all(code, checks, prefixes)

    def test_content_pause_chatgpt(self):
        code, checks = run_harness("pause_content_harness.js", {"HARNESS_ONLY": "identity", "HARNESS_SITE": "chatgpt"})
        self.assert_all(code, checks, ["P%d_chatgpt" % i for i in range(1, 9)])

    def test_content_pause_muse(self):
        code, checks = run_harness("pause_content_harness.js", {"HARNESS_ONLY": "identity", "HARNESS_SITE": "muse"})
        self.assert_all(code, checks, ["P%d_muse" % i for i in range(1, 9)])


if __name__ == "__main__":
    unittest.main()
