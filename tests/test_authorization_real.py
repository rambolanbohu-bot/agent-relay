#!/usr/bin/env python3
"""RC15 candidate 4 (P0-A / P0-B) in REAL Chrome with SYNTHETIC chat pages (opt-in).

Runs tests/authorization_real.mjs: the real extension in real Chrome; every
request to chatgpt.com / muse.ai is answered by a synthetic local chat page
(request interception), every other request is aborted. No real site, no
account, no login, no human check. On Linux the real native_host.py and
adapter.py are also exercised end to end (AUTH_NATIVE_HOST=1).

Positive control: candidate 3's background.js and content.js, in the same
real browser, must show the original defects (unauthorized page text sent
to the host; unauthorized sends typed into a chat).

Skipped unless RC15_REAL_ENTRY (pinned chrome-devtools-mcp entry; its bundled
Puppeteer is used) and RC15_REAL_CHROME are set. Set RC15_REAL_REQUIRED=1 to
turn a missing configuration into a failure (CI). NOT a user acceptance.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
NEEDED = ("RC15_REAL_ENTRY", "RC15_REAL_CHROME")
C3_ZIP = os.path.join(PKG, "candidate", "rc15", "rc15-candidate-3-2ae459d.zip")
CONFIGURED = all(os.environ.get(k) for k in NEEDED) and shutil.which("node")
if os.environ.get("RC15_REAL_REQUIRED") and not CONFIGURED:
    raise RuntimeError("RC15_REAL_REQUIRED is set but RC15_REAL_ENTRY / RC15_REAL_CHROME / node are missing")


def run_real(**env):
    full = dict(os.environ, **env)
    proc = subprocess.run([shutil.which("node"), os.path.join(HERE, "authorization_real.mjs")],
                          capture_output=True, text=True, timeout=900, env=full)
    try:
        return json.loads(proc.stdout.strip().splitlines()[-1])["results"]
    except (ValueError, IndexError, KeyError):
        raise AssertionError("no JSON from authorization_real.mjs: %r / %r" % (proc.stdout[-2000:], proc.stderr[-3000:]))


def dormant(d):
    return isinstance(d, dict) and not d["active"] and not d["watching"] and \
        all(d["counts"][k] == 0 for k in ("observers_started", "reply_reads", "hashes", "runtime_messages"))


@unittest.skipUnless(CONFIGURED, "real Chrome not configured (opt-in)")
class RealAuthorization(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = {"AUTH_NATIVE_HOST": "1"} if sys.platform.startswith("linux") else {}
        if os.environ.get("AUTH_SCREENSHOT"):
            env["AUTH_SCREENSHOT"] = os.environ["AUTH_SCREENSHOT"]
        cls.r = run_real(**env)
        if cls.r.get("error"):
            raise AssertionError(cls.r["error"])
        cls.m = cls.r["main"]

    def test_T06_T07_unauthorized_pages_stay_dormant(self):
        for page in ("a", "b", "m"):
            self.assertTrue(dormant(self.m["T06"][page]), self.m["T06"][page])
        self.assertTrue(dormant(self.m["T07"]["a"]) and dormant(self.m["T07"]["b"]))
        self.assertEqual(self.m["T07"]["posts"], [])
        self.assertTrue(dormant(self.m["unauth_diag"]["a"]) and dormant(self.m["unauth_diag"]["b"]))

    def test_T01_T02_T04_T08_unauthorized_commands_refused_nothing_typed(self):
        for key in ("T01", "T02", "T04"):
            self.assertEqual((self.m[key]["error"], self.m[key]["delivery"]), ("not_authorized", "not_sent"), key)
        self.assertTrue(all(x["error"] == "not_authorized" and "content" not in x for x in self.m["T08"]))
        self.assertEqual([self.m["unauth_sends"][p]["sends"] for p in ("a", "b", "m")], [[], [], []])

    def test_T09_T13_user_grant_from_the_popup_sends_nothing(self):
        self.assertIn(self.m["T09"]["path"], ("popup_button", "popup_api"))
        self.assertTrue(self.m["T09"]["status"]["sites"]["chatgpt"]["authorized"])
        self.assertEqual(self.m["T13"]["a"]["sends"], [])
        self.assertTrue(self.m["T13"]["diag"]["active"])
        self.assertFalse(self.m["T13"]["diag"]["watching"])

    def test_T11_T12_T14_only_the_granted_chat_and_only_the_new_reply(self):
        t11, t14 = self.m["T11"], self.m["T14"]
        self.assertEqual((t11["ok"], t11["delivery"], t11["session_id"]), (True, "message_sent", "P-1"))
        self.assertEqual(self.m["after_send"]["a"]["sends"], ["RC15-SYNTH-SEND-1"])
        self.assertEqual(self.m["after_send"]["b"]["sends"], [])
        self.assertTrue(dormant(self.m["after_send"]["diag_b"]))
        self.assertEqual((t14["found"], t14["content"], t14["reply_to_nonce"]),
                         (True, "SYNTH-REPLY to RC15-SYNTH-SEND-1", t11["nonce"]))

    def test_T27_only_one_reply_complete_for_our_send_without_text(self):
        posts = self.m["T27"]["posts"]
        rc = [p for p in posts if p["type"] == "reply_complete"]
        self.assertEqual(len(rc), 1)
        self.assertEqual(rc[0]["nonce"], self.m["T11"]["nonce"])
        self.assertNotIn("content", rc[0])
        self.assertNotIn("SYNTH-PRIVATE", json.dumps(posts))
        self.assertNotIn("SYNTH-HISTORY", json.dumps(posts))
        self.assertTrue(dormant(self.m["T27"]["diag_b"]))

    def test_T17_T18_chat_switch_and_revoke_stop_everything(self):
        self.assertEqual(self.m["T17"]["read"]["error"], "not_authorized")
        self.assertFalse(self.m["T17"]["diag"]["active"] or self.m["T17"]["diag"]["watching"])
        self.assertFalse(self.m["T18"]["diag"]["active"] or self.m["T18"]["diag"]["watching"])
        self.assertEqual(self.m["T18"]["send"]["error"], "not_authorized")

    def test_T19_T26_revoke_during_a_send(self):
        posts = self.m["T19"]["posts"]
        self.assertFalse([p for p in posts if p["type"] == "reply_complete"])
        self.assertNotIn("SYNTH-REPLY to RC15-SYNTH-SEND-RACE", json.dumps(posts))
        sent = [p for p in posts if p["type"] == "send_result"]
        self.assertEqual(len(sent), 1)
        self.assertIn(sent[0]["delivery"], ("message_sent", "uncertain"))  # clicked before the revoke: never resent
        self.assertEqual(self.m["T19"]["sends"]["sends"].count("RC15-SYNTH-SEND-RACE"), 1)
        self.assertFalse(self.m["T19"]["diag"]["active"] or self.m["T19"]["diag"]["watching"])

    def test_T10_muse(self):
        t = self.m["T10"]
        self.assertEqual((t["send"]["ok"], t["send"]["origin"]), (True, "https://muse.ai"))
        self.assertEqual((t["read"]["content"], t["read"]["reply_to_nonce"]),
                         ("SYNTH-REPLY to RC15-SYNTH-MUSE-1", t["send"]["nonce"]))

    def test_T15_T16_T21_tab_close_navigation_browser_restart(self):
        self.assertEqual(self.m["T16"]["error"], "not_authorized")
        self.assertEqual(self.m["T15"]["send"]["error"], "not_authorized")
        self.assertEqual(self.m["T15"]["d"]["sends"], [])
        self.assertTrue(self.m["T21_before"]["ok"])
        self.assertEqual(self.m["T21"]["send"]["error"], "not_authorized")
        self.assertEqual(self.m["T21"]["sends"]["sends"], [])

    @unittest.skipUnless(sys.platform.startswith("linux"), "native host scenario registers a POSIX host script")
    def test_native_host_boundary_end_to_end(self):
        n = self.r["native_host"]
        self.assertEqual(n["unauth_health"]["detail"]["error"], "not_authorized")
        self.assertEqual((n["unauth_send"]["error"], n["unauth_send"]["delivery"]), ("not_authorized", "not_sent"))
        self.assertTrue(n["health"]["ok"])
        self.assertEqual((n["read_before_send"]["ok"], n["read_before_send"]["found"]), (True, False))
        self.assertTrue(n["send"]["ok"])
        self.assertEqual(n["read"]["content"], "SYNTH-REPLY to RC15-SYNTH-NH-SEND-1")
        self.assertEqual(n["outbox"], dict(n["outbox"], private_text=False, history_text=False,
                                           reply_text=True, reply_complete=1))
        self.assertEqual(n["sends"]["a"]["sends"], ["RC15-SYNTH-NH-SEND-1"])
        self.assertEqual(n["sends"]["b"]["sends"], [])
        self.assertTrue(json.loads(n["verify"])["ok"])


@unittest.skipUnless(CONFIGURED and os.path.isfile(C3_ZIP), "real Chrome or candidate 3 ZIP not available")
class RealPositiveControl(unittest.TestCase):
    """Candidate 3 in the same real browser must show the defects candidate 4 fixes."""

    def test_candidate_3_streams_private_text_and_sends_without_authorization(self):
        tmp = tempfile.mkdtemp(prefix="rc15-c3-real-")
        try:
            with zipfile.ZipFile(C3_ZIP) as zf:
                for name in ("background.js", "content.js"):
                    with open(os.path.join(tmp, name), "wb") as handle:
                        handle.write(zf.read("transport/extension/" + name))
            r = run_real(BG_SOURCE=os.path.join(tmp, "background.js"),
                         CONTENT_SOURCE=os.path.join(tmp, "content.js"), AUTH_STOP_AFTER="unauth")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        m = r.get("main") or r["partial"]["main"]
        leaked = [p.get("content") for p in m["T07"]["posts"] if p.get("type") == "reply_complete"]
        self.assertIn("SYNTH-PRIVATE-A-1", leaked)   # P0-B: unauthorized private text reached the host
        typed = m["unauth_sends"]["a"]["sends"] + m["unauth_sends"]["m"]["sends"]
        self.assertIn("RC15-SYNTH-T02", typed)       # P0-A: the only Muse tab was bound automatically


if __name__ == "__main__":
    unittest.main()
