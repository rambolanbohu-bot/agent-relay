#!/usr/bin/env python3
"""RC15 candidate 5 (P0-B layer 1, P0-A page side): live chat identity.

Runs tests/content_js_harness.js in identity mode (HARNESS_ONLY=identity)
once as a ChatGPT page and once as a Muse page. Each B check switches the
chat (single-page-app navigation: same document, new location) at a
different step: before a read, during the read retry, while the hash is
pending, before/inside the completion observer, during the settle timer,
during the completion hash, before the click, before typing, during the
send confirmation; plus switch-away-and-back, expiry and an activate for a
chat the page no longer shows. After the switch nothing may be read, hashed
or forwarded (the content script's own counters must not move). B00 is the
control: the same read on the unchanged chat works. AP1..AP4 cover the page
side of the grant lifecycle (armed but not committed, commit timeout, late
activate for a cancelled grant, commit after cancel).

CONTENT_SOURCE=<content.js> runs another content script (positive control).
"""

import json
import os
import shutil
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def run_identity(site, source=None):
    node = shutil.which("node")
    env = dict(os.environ, HARNESS_ONLY="identity", HARNESS_SITE=site)
    if source:
        env["CONTENT_SOURCE"] = source
    proc = subprocess.run([node, os.path.join(HERE, "content_js_harness.js")],
                          capture_output=True, text=True, timeout=240, env=env)
    try:
        result = json.loads(proc.stdout)
    except ValueError:
        return proc.returncode, {"_crash": proc.stdout[-2000:] + proc.stderr[-2000:]}
    return proc.returncode, {c["name"]: c for c in result.get("checks", [])}


class LiveIdentityTests(unittest.TestCase):
    def setUp(self):
        if not shutil.which("node"):
            self.skipTest("node not available")

    def _site(self, site):
        code, checks = run_identity(site)
        failed = {k: v.get("detail") for k, v in checks.items() if not v.get("pass", False)}
        self.assertEqual(failed, {}, failed)
        names = set(checks)
        for n in ["B%02d" % i for i in range(0, 13)] + ["AP1", "AP2", "AP3", "AP4"]:
            self.assertTrue(any(x.startswith(n + "_" + site + "_") for x in names), n)
        self.assertEqual(code, 0)

    def test_chatgpt_live_identity(self):
        self._site("chatgpt")

    def test_muse_live_identity(self):
        self._site("muse")


if __name__ == "__main__":
    unittest.main()
