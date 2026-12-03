"""The test runner must abort a hung run quickly and show where it is stuck."""
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


class HangWatchdogTests(unittest.TestCase):
    def run_code(self, code, seconds):
        env = dict(os.environ, AGENT_RELAY_TEST_HANG_SECONDS=str(seconds))
        return subprocess.run([sys.executable, "-c", code], cwd=HERE, env=env,
                              capture_output=True, text=True, timeout=60)

    def test_hung_run_is_aborted_with_stacks(self):
        code = ("import run_tests, time\nrun_tests.arm_hang_watchdog()\n"
                "def stuck_here():\n    time.sleep(30)\nstuck_here()")
        done = self.run_code(code, 1)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("Timeout (0:00:01)", done.stderr)
        self.assertIn("stuck_here", done.stderr)

    def test_zero_disables_and_normal_run_is_unaffected(self):
        done = self.run_code("import run_tests; print(run_tests.arm_hang_watchdog())", 0)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "0"))

    def test_bad_value_falls_back_to_default(self):
        done = self.run_code("import run_tests; print(run_tests.arm_hang_watchdog(77))", "abc")
        self.assertEqual(done.stdout.strip(), "77")


if __name__ == "__main__":
    unittest.main()
