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

RC15 candidate 5: c5_lifecycle (delayed grant receipts with stop meanwhile;
SPA chat switch racing an in-flight read with the background's navigation
listener disabled in the test copy; both sites) and, on Linux, c5_host (the
real native host is killed mid-send and restarted by the extension, a real
service-worker stop, extension reload). Positive control 2: candidate 4's
background.js and content.js in the same scenario must show the late grant
and the relayed read after a chat switch.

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
C4_ZIP = os.path.join(PKG, "candidate", "rc15", "rc15-candidate-4-88ae202.zip")
C5_ZIP = os.path.join(PKG, "candidate", "rc15", "rc15-candidate-5-bf0f63d.zip")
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


    # --- candidate 5 ---------------------------------------------------------------
    def test_c5_delayed_grant_receipts_never_become_grants(self):
        c = self.r["c5_lifecycle"]
        for key in ("chatgpt_delayresp", "muse_delayresp", "chatgpt_delaymsg"):
            x = c[key]
            self.assertEqual(x["grant"].get("error"), "authorization_cancelled", key)   # the popup is told; no success
            self.assertFalse(x["status"]["authorized"] or x["status"]["pending"], key)
            self.assertFalse(x["diag"]["active"] or x["diag"]["armed"], (key, x["diag"]))
            self.assertEqual(x["read"]["error"], "not_authorized", key)
            self.assertEqual(x["sends"]["sends"], [], key)
            self.assertEqual(x["diag"]["counts"]["reply_reads"] + x["diag"]["counts"]["hashes"], 0, key)
        late = c["chatgpt_delaymsg"]["diag"]["counts"]
        self.assertEqual(late["activations"], 0)
        self.assertGreaterEqual(late["dead_grant_refused"], 1)   # the late activate was refused

    def test_c5_spa_switch_racing_a_read_relays_nothing(self):
        for site in ("chatgpt", "muse"):
            x = self.r["c5_lifecycle"]["spa_" + site]
            self.assertTrue(x["grant"]["ok"] and x["send"]["ok"] and x["send2"]["ok"], site)
            self.assertTrue(x["control_found"] and x["control_has_reply"], site)   # control: same chat works
            self.assertEqual(len(x["race"]), 1, site)
            race = x["race"][0]
            self.assertEqual((race["ok"], race["found"]), (False, False), site)
            self.assertNotIn("content", race)
            self.assertIn(race["error"], ("chat_identity_changed", "authorization_revoked"), site)
            self.assertFalse(x["leaked"], site)
            self.assertFalse(x["after"]["active"], site)
            self.assertGreaterEqual(x["after"]["counts"]["identity_mismatch"], 1, site)
            self.assertEqual(x["after"]["counts"]["runtime_messages"], x["before"]["counts"]["runtime_messages"], site)
            self.assertEqual(x["late"]["error"], "not_authorized", site)

    @unittest.skipUnless(sys.platform.startswith("linux"), "native host scenario registers a POSIX host script")
    def test_c5_real_host_restart_worker_stop_and_reload(self):
        h = self.r["c5_host"]
        self.assertTrue(h["grant"]["ok"] and h["send1"]["ok"])
        self.assertEqual(h["read1"]["content"], "SYNTH-REPLY to RC15-C5-NH-SEND-1")
        # host killed while send 2 waited for its confirmation
        self.assertIs(h["killed"], True)
        self.assertNotEqual(h["pid1"], h["pid2"])
        self.assertEqual((h["send2"]["ok"], h["send2"].get("delivery")), (False, "uncertain"))
        self.assertEqual(h["sends_after_restart"]["sends"].count("RC15-C5-NH-SEND-2"), 1)
        self.assertEqual(h["sends_final"]["sends"].count("RC15-C5-NH-SEND-2"), 1)   # never resent
        self.assertIn("no_forwarded_command", h["disk"]["drops"])   # the late result reached a NEW host: refused
        self.assertEqual(h["read2"]["error"], "reply_not_linked_to_transaction")
        self.assertEqual(h["disk"]["duplicate_accepted"], [])
        self.assertEqual(h["disk"]["journal_sends"], h["disk"]["journal_unique"])
        self.assertLessEqual(h["disk"]["reply2_bodies"], 1)
        # real worker stop: the host is restarted, the verified grant is restored
        self.assertEqual(h["worker_stop"], "stopAllWorkers")
        self.assertNotEqual(h["pid3"], h["pid2"])
        self.assertTrue(h["status_after_worker_restart"]["authorized"])
        self.assertTrue(h["send3"]["ok"])
        # extension reload: nothing is sent afterwards (see KNOWN-LIMITATIONS: the
        # reloaded test extension does not come back under Puppeteer)
        self.assertFalse(h["send4"]["ok"])
        self.assertNotIn("RC15-C5-NH-SEND-4", h["sends_final"]["sends"])


    # --- candidate 6 ---------------------------------------------------------------
    def test_c6_first_async_grant_boundary(self):
        for site in ("chatgpt", "muse"):
            x = self.r["c6_lifecycle"]["first_get_" + site]
            for key in ("afterStop", "afterSwitch"):
                y = x[key]
                self.assertNotEqual(y["grant"].get("ok"), True, (site, key))
                self.assertFalse(y["status"]["authorized"] or y["status"]["pending"], (site, key))
                self.assertFalse(y["diag"]["active"] or y["diag"]["armed"], (site, key))
                self.assertEqual(y["diag"]["counts"]["reply_reads"] + y["diag"]["counts"]["hashes"], 0, (site, key))
                self.assertEqual(y["read"]["error"], "not_authorized", (site, key))
            self.assertEqual(x["afterSwitch"]["sends"]["sends"], [])

    def test_c6_pause_and_quick_resume_never_revive_a_pending_send(self):
        for site in ("chatgpt", "muse"):
            x = self.r["c6_lifecycle"]["pause_" + site]
            self.assertTrue(x["grant"]["ok"])
            self.assertTrue(x["paused"]["ok"] and x["paused"]["paused"] and x["paused"]["pages_confirmed"], x["paused"])
            self.assertEqual((x["old"]["delivery"], x["old"]["error"]), ("not_sent", "paused_by_user"), site)
            self.assertEqual(x["sendsAfterPause"]["sends"], [], site)
            self.assertTrue(x["fresh"]["ok"], site)                            # new work after the resume runs
            self.assertEqual(x["sendsFinal"]["sends"], ["RC15-C6-AFTER-" + site])

    @unittest.skipUnless(sys.platform.startswith("linux"), "native host scenario registers a POSIX host script")
    def test_c6_second_host_and_two_way_relay(self):
        h = self.r["c6_host"]
        self.assertTrue(all(g["ok"] for g in h["grants"]))
        self.assertEqual(h["second_host"], {"status": 3, "busy": True})       # refused, dispatched nothing
        self.assertEqual([(r["site"], r["send_ok"], r["read_found"], r["content"]) for r in h["relay"]],
                         [("chatgpt", True, True, "SYNTH-REPLY to RC15-C6-RELAY-1"),
                          ("muse", True, True, "SYNTH-REPLY to RC15-C6-RELAY-2"),
                          ("chatgpt", True, True, "SYNTH-REPLY to RC15-C6-RELAY-3")])
        self.assertEqual((h["read_again"]["ok"], h["read_again"]["found"], h["read_again"]["reason"]),
                         (True, False, "reply_already_consumed"))
        self.assertEqual(h["sends"]["chatgpt"]["sends"], ["RC15-C6-RELAY-1", "RC15-C6-RELAY-3"])
        self.assertEqual(h["sends"]["muse"]["sends"], ["RC15-C6-RELAY-2"])
        self.assertEqual(h["duplicate_accepted"], [])


@unittest.skipUnless(CONFIGURED and os.path.isfile(C5_ZIP), "real Chrome or candidate 5 ZIP not available")
class RealPositiveControlCandidate5(unittest.TestCase):
    """Candidate 5 in the same real-Chrome scenario must show the first-async and pause defects."""

    def test_candidate_5_first_async_grant_and_pause(self):
        tmp = tempfile.mkdtemp(prefix="rc15-c5-real-")
        try:
            with zipfile.ZipFile(C5_ZIP) as zf:
                for name in ("background.js", "content.js"):
                    with open(os.path.join(tmp, name), "wb") as handle:
                        handle.write(zf.read("transport/extension/" + name))
            r = run_real(BG_SOURCE=os.path.join(tmp, "background.js"),
                         CONTENT_SOURCE=os.path.join(tmp, "content.js"), AUTH_ONLY="c6_lifecycle")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        c = r.get("c6_lifecycle") or r["partial"]["c6_lifecycle"]
        stop = c["first_get_chatgpt"]["afterStop"]
        self.assertTrue(stop["grant"].get("ok") is True or stop["status"]["authorized"], stop)   # granted after stop
        p = c["pause_chatgpt"]
        self.assertIn("RC15-C6-PAUSED-chatgpt", p["sendsAfterPause"]["sends"] + p["sendsFinal"]["sends"])  # clicked after pause


@unittest.skipUnless(CONFIGURED and os.path.isfile(C4_ZIP), "real Chrome or candidate 4 ZIP not available")
class RealPositiveControlCandidate4(unittest.TestCase):
    """Candidate 4 in the same real-Chrome scenario must show the P0-A / P0-B defects."""

    def test_candidate_4_late_grant_and_read_after_switch(self):
        tmp = tempfile.mkdtemp(prefix="rc15-c4-real-")
        try:
            with zipfile.ZipFile(C4_ZIP) as zf:
                for name in ("background.js", "content.js"):
                    with open(os.path.join(tmp, name), "wb") as handle:
                        handle.write(zf.read("transport/extension/" + name))
            r = run_real(BG_SOURCE=os.path.join(tmp, "background.js"),
                         CONTENT_SOURCE=os.path.join(tmp, "content.js"), AUTH_ONLY="c5_lifecycle")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        c = r.get("c5_lifecycle") or r["partial"]["c5_lifecycle"]
        late = c["chatgpt_delayresp"]
        # P0-A: after the user pressed stop, the late activate answer still armed the page.
        self.assertTrue(late["diag"]["active"] or late["status"]["authorized"], late)
        # P0-B: a read racing an SPA chat switch was relayed (candidate 4 had no live identity check).
        races = [c["spa_" + s]["race"] for s in ("chatgpt", "muse") if ("spa_" + s) in c]
        self.assertTrue(any(x and (x[0].get("found") or "content" in x[0]) for x in races) or
                        any(c["spa_" + s]["after"]["active"] for s in ("chatgpt", "muse") if ("spa_" + s) in c),
                        races)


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
