#!/usr/bin/env python3
"""RC15 candidate 2 (P0-A) against REAL Chrome (opt-in, Linux only).

Runs tests/background_reconnect_real.mjs: the real extension (test copy,
HOST_NAME com.agentrelay.host.e2e, manifest unchanged) in real Chrome, with
fake native hosts registered only inside throwaway profiles. Skipped unless
RC15_REAL_ENTRY (pinned chrome-devtools-mcp entry; its bundled Puppeteer is
used) and RC15_REAL_CHROME are set. Takes about 3.5 minutes. NOT Windows
evidence.
"""

import json
import os
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
NEEDED = ("RC15_REAL_ENTRY", "RC15_REAL_CHROME")


@unittest.skipUnless(all(os.environ.get(k) for k in NEEDED) and sys.platform.startswith("linux")
                     and shutil.which("node"), "real Chrome not configured (opt-in, Linux)")
class RealReconnect(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        proc = subprocess.run([shutil.which("node"), os.path.join(HERE, "background_reconnect_real.mjs")],
                              capture_output=True, text=True, timeout=900)
        cls.results = {r["scenario"]: r for r in json.loads(proc.stdout)["results"]}

    def test_unregistered_host_stops_after_five_backed_off_retries(self):
        r = self.results["unregistered"]
        self.assertEqual(r["reconnect_delays_ms"], [1000, 2000, 4000, 8000, 16000])
        self.assertEqual((r["circuit_open_lines"], r["lines_after_stop"], r["confirmed_lines"]), (1, 0, 0))
        self.assertEqual(r["link"], {"drops": [], "open": True, "reconnects": 5})

    def test_host_start_failure_is_bounded(self):
        r = self.results["exit_at_start"]
        self.assertEqual(r["host_spawns"], 6)
        self.assertEqual(r["reconnect_delays_ms"], [1000, 2000, 4000, 8000, 16000])

    def test_confirmed_but_repeatedly_dropping_host_is_bounded(self):
        r = self.results["repeated_drop"]
        self.assertEqual((r["host_spawns"], r["confirmed_lines"], r["circuit_open_lines"]), (5, 5, 1))
        self.assertTrue(r["link"]["open"])

    def test_healthy_host_one_connection_and_single_delivery(self):
        r = self.results["healthy"]
        self.assertEqual((r["host_spawns"], r["confirmed_lines"], r["reconnect_delays_ms"]), (1, 1, []))
        self.assertEqual(r["envelope_received_times"], 1)

    def test_worker_restart_does_not_bypass_and_browser_restart_recovers(self):
        r = self.results["worker_restart"]
        self.assertEqual(r["spawns_when_circuit_opened"], 6)
        self.assertTrue(r["worker_gone_after_kill"])
        self.assertTrue(r["worker_alive_after_wake"])
        self.assertEqual(r["spawns_after_wake"], 6)
        self.assertTrue(r["link_after_wake"]["open"])
        self.assertEqual(r["spawns_after_browser_restart"], 12)


if __name__ == "__main__":
    unittest.main()
