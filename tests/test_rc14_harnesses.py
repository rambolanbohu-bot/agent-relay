"""Node harnesses for content.js that must be run as tests (core).

Why this file exists: tests/rc14v5_b4_harness.js and rc14v6_stop_harness.js
were shipped but no test ran them, so a failing harness could never fail CI.
Each harness prints one JSON object {all_pass, checks} and sets the process
exit code; these tests also assert that the two agree (exit 0 iff all_pass),
which guards the "failed harness exits 0" class of defect.
"""
import json
import os
import shutil
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def run_harness(name):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node unavailable")
    done = subprocess.run([node, os.path.join(HERE, name)], capture_output=True,
                          text=True, encoding="utf-8", timeout=120)
    text = done.stdout
    data = json.loads(text[text.index("{"):])
    return done.returncode, data


class TestRc14Harnesses(unittest.TestCase):
    def check_harness(self, name, minimum, required):
        code, data = run_harness(name)
        failed = [c["name"] for c in data["checks"] if not c["pass"]]
        self.assertEqual(failed, [], name)
        self.assertTrue(data["all_pass"], name)
        self.assertEqual(code, 0, name)
        self.assertGreaterEqual(len(data["checks"]), minimum)
        names = {c["name"] for c in data["checks"]}
        self.assertTrue(set(required) <= names, name)

    def test_b4_background_confirmation_harness_v6(self):
        self.check_harness("rc14v6_b4_harness.js", 11,
                           ["b4_unique_exact_prompt_new_reply_pass", "b4_generic_prompt_rejected",
                            "legacy_r11_confirmation_unchanged"])

    def test_stop_button_harness(self):
        self.check_harness("rc14v6_stop_harness.js", 4,
                           ["chinese_stop_button_send_not_sent", "chinese_stop_button_zero_clicks"])

    def test_exit_code_agrees_with_all_pass_for_every_harness(self):
        for name in ("rc14v6_b4_harness.js", "rc14v6_stop_harness.js", "rc14v5_b4_harness.js"):
            code, data = run_harness(name)
            self.assertEqual(code == 0, data["all_pass"], name)

    def test_original_v5_harness_is_superseded_by_v6_content(self):
        """The shipped v5 harness tests the v5 prompt contract. content.js is
        v6 and accepts only the v6 prompt, so exactly one positive check fails.
        This pins the known state; if it changes, re-read RC15-STATUS D2/D3."""
        code, data = run_harness("rc14v5_b4_harness.js")
        self.assertEqual(code, 1)
        self.assertEqual([c["name"] for c in data["checks"] if not c["pass"]],
                         ["b4_unique_exact_prompt_new_reply_pass"])


if __name__ == "__main__":
    unittest.main()
