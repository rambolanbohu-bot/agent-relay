#!/usr/bin/env python3
"""RC15 candidate 2 (P0-A): bounded, confirmed native-host reconnects in
transport/extension/background.js.

Runs tests/background_reconnect_harness.js, which loads the REAL
background.js with stubbed chrome globals, fake timers and a
chrome.storage.session stub shared across simulated service-worker
restarts. Covers: host not registered / failing to start / confirmed then
repeatedly dropping, the 5-retry cap with 1-2-4-8-16 s backoff, budget
refill only on a well-formed host message, worker restarts not resetting
the budget, operator-only recovery (extension reload, browser restart),
duplicate lifecycle events, stale port callbacks, and no re-sends.
Simulation only; see test_background_reconnect_real.py for real Chrome.
"""

import json
import os
import shutil
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


class TestBackgroundReconnect(unittest.TestCase):
    def test_reconnect_contract(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available for background.js harness")
        proc = subprocess.run([node, os.path.join(HERE, "background_reconnect_harness.js")],
                              capture_output=True, text=True, timeout=60)
        try:
            result = json.loads(proc.stdout)
        except ValueError:
            self.fail("harness did not print JSON: stdout=%r stderr=%r" % (proc.stdout, proc.stderr))
        failed = [c for c in result.get("checks", []) if not c.get("pass")]
        self.assertEqual(failed, [])
        self.assertGreaterEqual(len(result["checks"]), 26)
        self.assertTrue(result.get("all_pass"))
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
