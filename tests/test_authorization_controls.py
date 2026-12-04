#!/usr/bin/env python3
"""RC15 candidate 4: the authorization/privacy tests can actually catch the defects.

Positive control: the SAME harnesses run against candidate 3's background.js
and content.js (from candidate/rc15/rc15-candidate-3-2ae459d.zip) must fail
on the original defects: unique-tab automatic binding, host tab_id binding,
content-script binding, and an observer started on page load.

Mutation tests: each mutant re-introduces one defect into a temporary copy
of the candidate-4 code; the named checks must fail.

RC15 candidate 5 adds:
- Positive control 2: candidate 4's background.js, content.js and
  native_host.py (from candidate/rc15/rc15-candidate-4-88ae202.zip) must fail
  the candidate-5 lifecycle (A01..A10), live-identity (B01..B12, L2) and
  replay (C01..C15) checks.
- Mutations M8..M15, each re-introducing one candidate-5 defect: the cancel
  check removed, late grant writing restored, the live identity check removed,
  reliance on navigation events alone restored, the consumption check
  removed, acceptance from the historical inbox restored, the stale-command
  check removed, the dispatch persistence guard removed.

Synthetic data only. Skipped when node or (for the positive controls) the
candidate ZIPs are absent (e.g. inside a built release directory).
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
EXT = os.path.join(PKG, "transport", "extension")
C3_ZIP = os.path.join(PKG, "candidate", "rc15", "rc15-candidate-3-2ae459d.zip")
C4_ZIP = os.path.join(PKG, "candidate", "rc15", "rc15-candidate-4-88ae202.zip")
HOST = os.path.join(PKG, "transport", "native_host.py")


def run(harness, env_key, source, fast=True, extra=None):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not available")
    env = dict(os.environ, **{env_key: source})
    if fast:
        env["HARNESS_ONLY"] = "auth"
    env.update(extra or {})
    proc = subprocess.run([node, os.path.join(HERE, harness)], capture_output=True, text=True,
                          timeout=240, env=env)
    text = proc.stdout
    data = json.loads(text[text.index("{"):])
    return proc.returncode, {c["name"]: c["pass"] for c in data["checks"]}


def mutant(name, original, replacements):
    with open(original, encoding="utf-8") as handle:
        src = handle.read()
    for old, new in replacements:
        if src.count(old) != 1:
            raise AssertionError("mutation anchor not found once: %r" % old[:60])
        src = src.replace(old, new)
    path = os.path.join(tempfile.mkdtemp(prefix="rc15-mut-"), name)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(src)
    return path


def identity(source, site="chatgpt"):
    """content_js_harness.js identity mode (B00..B12, AP1..AP4) for one site."""
    return run("content_js_harness.js", "CONTENT_SOURCE", source, fast=False,
               extra={"HARNESS_ONLY": "identity", "HARNESS_SITE": site})


def host_tests(source, names):
    """Run named tests of tests/test_host_replay.py against another native_host.py.
    Returns {name: passed}."""
    out = {}
    for name in names:
        proc = subprocess.run([sys.executable, os.path.join(HERE, "test_host_replay.py"),
                               "ReplayTests." + name], capture_output=True, text=True, timeout=240,
                              env=dict(os.environ, HOST_SOURCE=source))
        out[name] = proc.returncode == 0
    return out


BG = os.path.join(EXT, "background.js")
CT = os.path.join(EXT, "content.js")
AUTO_GRANT = ('{ grant_id: "m", site: siteKey, tab_id: 1, document_id: undefined, chat_key: null, '
              'chat_pending: true, send_dispatched: true, adopted: true, state: "active", generation: 0, '
              'expires_at: 1e15 }')
UNIQUE_BIND = '''  if (!g) {
    chrome.tabs.query({ url: "https://" + SITES[siteKey].host + "/*" }, function (ts) {
      var mine = (ts || []).filter(function (t) { return siteOfUrl(t.url) === siteKey; });
      if (mine.length === 1) {
        grants[siteKey] = { grant_id: "auto", site: siteKey, tab_id: mine[0].id, document_id: undefined,
          chat_key: chatIdentity(siteKey, mine[0].url).key, chat_pending: false, generation: 0,
          state: "active", expires_at: Date.now() + 1e9 };
        routeHostCommand(msg);
      } else routingError(msg, "not_authorized");
    });
    return;
  }
  if (false) {'''


class PositiveControl(unittest.TestCase):
    """Candidate 3's code must FAIL the candidate-4 checks (the defects are detectable)."""

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(C3_ZIP):
            raise unittest.SkipTest("candidate 3 ZIP not present (release directory)")
        cls.tmp = tempfile.mkdtemp(prefix="rc15-c3-")
        with zipfile.ZipFile(C3_ZIP) as zf:
            for name in ("background.js", "content.js"):
                with open(os.path.join(cls.tmp, name), "wb") as handle:
                    handle.write(zf.read("transport/extension/" + name))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_candidate_3_background_auto_binds(self):
        code, checks = run("background_js_harness.js", "BG_SOURCE", os.path.join(self.tmp, "background.js"))
        self.assertEqual(code, 1)
        for name in ("T01_single_chatgpt_tab_unauthorized_send_refused",
                     "T02_single_muse_tab_unauthorized_send_refused",
                     "T04_host_tab_id_is_not_an_authorization",
                     "T05_unauthorized_page_message_dropped_and_binds_nothing"):
            self.assertIs(checks.get(name), False, name)

    def test_candidate_3_content_observes_on_page_load(self):
        code, checks = run("content_js_harness.js", "CONTENT_SOURCE", os.path.join(self.tmp, "content.js"))
        self.assertEqual(code, 1)
        self.assertIs(checks.get("dormant_on_load_no_observer_no_message"), False)


class PositiveControlCandidate4(unittest.TestCase):
    """Candidate 4's code must FAIL the candidate-5 checks (the three P0s are detectable)."""

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(C4_ZIP):
            raise unittest.SkipTest("candidate 4 ZIP not present (release directory)")
        cls.tmp = tempfile.mkdtemp(prefix="rc15-c4-")
        with zipfile.ZipFile(C4_ZIP) as zf:
            for name in ("transport/extension/background.js", "transport/extension/content.js",
                         "transport/native_host.py"):
                with open(os.path.join(cls.tmp, os.path.basename(name)), "wb") as handle:
                    handle.write(zf.read(name))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_candidate_4_background_late_grant_and_relay_after_switch(self):
        code, checks = run("background_js_harness.js", "BG_SOURCE", os.path.join(self.tmp, "background.js"))
        self.assertEqual(code, 1)
        for site in ("chatgpt", "muse"):
            for name in ("A02_%s_stop_while_waiting_for_activate_receipt_no_late_grant",
                         "A03_%s_revoke_while_waiting_for_activate_receipt_no_late_grant",
                         "A09_%s_old_callback_does_not_affect_newer_grant",
                         "A10_%s_command_waiting_for_readiness_cancelled_by_stop",
                         "L2_%s_result_after_unannounced_chat_switch_is_dropped"):
                self.assertIs(checks.get(name % site), False, name % site)
        self.assertIs(checks.get("new_chat_page_cannot_be_authorized"), False)

    def test_candidate_4_content_reads_after_spa_switch(self):
        for site in ("chatgpt", "muse"):
            code, checks = identity(os.path.join(self.tmp, "content.js"), site)
            self.assertEqual(code, 1)
            self.assertIs(checks.get("B00_%s_control_same_chat_read_works" % site), True)
            for i in range(1, 13):
                failed = [k for k, v in checks.items() if k.startswith("B%02d_%s_" % (i, site)) and v is False]
                self.assertTrue(failed, "B%02d %s not detected on candidate 4" % (i, site))

    def test_candidate_4_host_replays(self):
        res = host_tests(os.path.join(self.tmp, "native_host.py"),
                         ["test_C01_result_after_host_restart_is_refused",
                          "test_C02_consumed_result_replayed_after_restart_is_refused",
                          "test_C03_same_read_result_is_consumed_once",
                          "test_C09_crash_while_forwarding_never_redispatches",
                          "test_C11_expired_command_is_never_dispatched"])
        self.assertEqual({k for k, v in res.items() if v}, set(), res)


class MutationTests(unittest.TestCase):
    """Re-introduce one defect at a time; the matching checks must fail."""

    def bg(self, name, replacements, must_fail):
        code, checks = run("background_js_harness.js", "BG_SOURCE", mutant(name, BG, replacements))
        self.assertEqual(code, 1, name)
        for check in must_fail:
            self.assertIs(checks.get(check), False, (name, check))

    def ct(self, name, replacements, must_fail):
        code, checks = run("content_js_harness.js", "CONTENT_SOURCE", mutant(name, CT, replacements))
        self.assertEqual(code, 1, name)
        for check in must_fail:
            self.assertIs(checks.get(check), False, (name, check))

    def test_unmodified_code_passes_both_fast_harnesses(self):
        self.assertEqual(run("content_js_harness.js", "CONTENT_SOURCE", CT)[0], 0)
        self.assertEqual(run("background_js_harness.js", "BG_SOURCE", BG)[0], 0)

    def test_m1_authorization_check_removed(self):
        self.bg("m1.js", [("  var g = validGrant(siteKey);\n  if (!g) {",
                           "  var g = validGrant(siteKey) || " + AUTO_GRANT + ";\n  if (!g) {")],
                ["T01_single_chatgpt_tab_unauthorized_send_refused", "T04_host_tab_id_is_not_an_authorization"])

    def test_m2_unique_tab_autobind_restored(self):
        self.bg("m2.js", [("  var g = validGrant(siteKey);\n  if (!g) {",
                           "  var g = validGrant(siteKey);\n" + UNIQUE_BIND)],
                ["T01_single_chatgpt_tab_unauthorized_send_refused",
                 "T02_single_muse_tab_unauthorized_send_refused"])

    def test_m3_observer_started_on_page_load(self):
        self.ct("m3.js", [("  globalThis.__agentRelayDiag = function () {",
                           "  activation = { grant_id: \"auto\", generation: 0, committed: true, "
                           "chat_key: liveChatKey(), expires_at: 1e15 };\n"
                           "  startCompletionWatch(activation, null);\n"
                           "  globalThis.__agentRelayDiag = function () {")],
                ["dormant_on_load_no_observer_no_message"])

    def test_m4a_background_revocation_on_navigation_removed(self):
        self.bg("m4a.js", [("      var why = grantMatchesUrl(g, url);\n      if (why !== \"ok\") revoke(k, why);",
                            "      void g; void url;")],
                ["T16_navigation_to_another_site_ends_the_grant"])

    def test_m4b_content_revocation_removed(self):
        self.ct("m4b.js", [("  function deactivate() {\n",
                            "  function deactivate() {\n    return;\n")],
                ["T18_revoke_stops_the_watch_and_reports_nothing",
                 "T18b_commands_after_revoke_refused_without_reading"])

    def test_m4c_async_recheck_after_revoke_removed(self):
        # Every re-check on the async path after a revoke is removed (timer callback,
        # transaction check, hash callback, clearing the timer and the transaction).
        self.ct("m4c.js", [("        if (watch !== w || !stillActive(a)) return;\n        if (isStreaming()) return;",
                            "        if (isStreaming()) return;"),
                           ("    if (w.timer) clearTimeout(w.timer);\n    try { w.observer.disconnect(); }",
                            "    try { w.observer.disconnect(); }"),
                           ("    if (!stillActive(a) || !tx || tx.a !== a || !tx.clicked) return null;",
                            "    if (!tx || !tx.clicked) return null;"),
                           ("          if (watch !== w || !stillActive(a)) return;\n          stopCompletionWatch();",
                            "          stopCompletionWatch();"),
                           ("    activation = null;\n    tx = null;", "    activation = null;")],
                ["T19_pending_timer_after_revoke_transmits_nothing"])

    def test_m5_chat_identity_check_removed(self):
        self.bg("m5.js", [("function grantMatchesUrl(g, url) {\n", "function grantMatchesUrl(g, url) {\n  return \"ok\";\n")],
                ["T17_switch_to_another_chat_in_the_same_tab_ends_the_grant",
                 "L2_chatgpt_result_after_unannounced_chat_switch_is_dropped"])

    def test_m6_content_grant_check_removed(self):
        self.ct("m6.js", [("  function grantOf(msg) {\n",
                           "  function grantOf(msg) {\n    return activation || { grant_id: msg.grant_id, generation: msg.generation };\n")],
                ["unauthorized_read_refused", "T18b_commands_after_revoke_refused_without_reading"])

    def test_m7_reply_complete_sender_check_removed(self):
        self.bg("m7.js", [("  var v = verifyContentSender(msg, sender);\n  if (v.error)",
                           "  var v = { g: grants.chatgpt || grants.muse, siteKey: grants.chatgpt ? \"chatgpt\" : \"muse\" };\n  if (!v.g)")],
                ["T23_T24_T25_T27_forged_stale_subframe_and_unrelated_replies_dropped"])


def host_mutant(name, replacements):
    return mutant(name, HOST, replacements)


class Candidate5MutationTests(unittest.TestCase):
    """Candidate 5: each mutant re-introduces one P0 defect; the named checks must fail."""

    def bg(self, name, replacements, must_fail):
        code, checks = run("background_js_harness.js", "BG_SOURCE", mutant(name, BG, replacements))
        self.assertEqual(code, 1, name)
        for check in must_fail:
            self.assertIs(checks.get(check), False, (name, check))

    def host(self, name, replacements, must_fail):
        res = host_tests(host_mutant(name, replacements), must_fail)
        self.assertEqual({k for k, v in res.items() if v}, set(), (name, res))

    def test_unmodified_candidate_5_passes(self):
        for site in ("chatgpt", "muse"):
            self.assertEqual(identity(CT, site)[0], 0, site)
        self.assertEqual(run("background_js_harness.js", "BG_SOURCE", BG)[0], 0)

    def test_m8_cancel_check_removed(self):
        self.bg("m8.js", [("function requestLive(req) {\n  return ", "function requestLive(req) {\n  return true || ")],
                # A02/A03 stay closed even then: the page disarms on "deactivate" and
                # refuses the commit (defense in depth). A06/A09 isolate the background check.
                ["A06_chatgpt_newer_request_supersedes_old_late_callback_harmless",
                 "A06_muse_newer_request_supersedes_old_late_callback_harmless",
                 "A09_chatgpt_old_callback_does_not_affect_newer_grant",
                 "A09_muse_old_callback_does_not_affect_newer_grant"])

    def test_m9_late_grant_writing_restored(self):
        late = ('        if (!requestLive(req)) { g.state = "active"; grants[siteKey] = g; saveGrants(); '
                'tabMessage(g, { type: "commit", grant_id: g.grant_id, generation: g.generation }, function () {}); return; }\n')
        self.bg("m9.js", [('        if (!requestLive(req)) { cancelRequest(req, "no_longer_valid"); notifyDeactivate(g); return; }\n'
                           '        if (err || !resp', late + '        if (err || !resp')],
                ["A02_chatgpt_stop_while_waiting_for_activate_receipt_no_late_grant",
                 "A03_muse_revoke_while_waiting_for_activate_receipt_no_late_grant",
                 "A05_chatgpt_deadline_cancels_and_late_receipt_does_not_revive"])

    def test_m10_live_identity_check_removed(self):
        path = mutant("m10.js", CT, [("    if (Date.now() > a.expires_at || liveChatKey() !== a.chat_key) {\n      diag.identity_mismatch++;",
                                      "    if (Date.now() > a.expires_at) {\n      diag.identity_mismatch++;")])
        for site in ("chatgpt", "muse"):
            code, checks = identity(path, site)
            self.assertEqual(code, 1, site)
            for n in ("B01_%s_switch_before_read_nothing_read", "B03_%s_switch_during_hash_result_dropped",
                      "B07_%s_switch_before_click_never_clicked", "B09_%s_switch_during_confirmation_stops_uncertain"):
                self.assertIs(checks.get(n % site), False, n % site)

    def test_m11_navigation_events_only(self):
        # The background trusts tab navigation events alone: no live re-check of
        # the tab before relaying a result or while waiting for readiness.
        self.bg("m11.js", [('      var why = chrome.runtime.lastError || !tab ? "tab_closed" : grantMatchesUrl(g, tab.url);',
                            '      var why = chrome.runtime.lastError || !tab ? "tab_closed" : "ok";')],
                ["L2_chatgpt_result_after_unannounced_chat_switch_is_dropped",
                 "L2_muse_result_after_unannounced_chat_switch_is_dropped"])

    def test_m12_consumption_check_removed(self):
        self.host("m12.py", [('            if slot in req["consumed"]:\n                return False, "already_consumed"\n', "")],
                  ["test_C03_same_read_result_is_consumed_once", "test_C04_send_result_and_reply_complete_each_once",
                   "test_C08_concurrent_duplicate_envelopes"])

    def test_m13_historical_inbox_acceptance_restored(self):
        rebuild = ('        self._requests = {}\n'
                   '        for _line in self._complete_inbox_lines():\n'
                   '            try:\n'
                   '                _c = json.loads(_line)\n'
                   '            except ValueError:\n'
                   '                continue\n'
                   '            if isinstance(_c, dict) and isinstance(_c.get("nonce"), str):\n'
                   '                self._requests[_c["nonce"]] = {"type": _c.get("type"), "site": _c.get("site"), '
                   '"session_id": None, "generation": "old", "dispatched_at": time.time(), "state": "dispatched", '
                   '"consumed": set(), "cancelled": set()}\n')
        self.host("m13.py", [("        self._requests = {}\n", rebuild)],
                  ["test_C01_result_after_host_restart_is_refused",
                   "test_C02_consumed_result_replayed_after_restart_is_refused"])

    def test_m14_stale_command_check_removed(self):
        self.host("m14.py", [("            if now - issued > COMMAND_TTL_SECONDS or issued - now > CLOCK_SKEW_SECONDS:",
                              "            if False:")],
                  ["test_C11_expired_command_is_never_dispatched"])

    def test_m15_dispatch_persistence_guard_removed(self):
        # The offset is no longer made durable before forwarding (only after
        # the batch, as in candidate 4) and the send journal check is gone.
        self.host("m15.py", [("        self._offset = index + 1\n        self._write_offset(self._offset)\n        self._register(cmd)",
                              "        self._offset = index + 1\n        self._register(cmd)"),
                             ("            if nonce in self._journal_nonces:", "            if False:"),
                             ("            self._handle_command(cmd, index, in_backlog)",
                              "            self._handle_command(cmd, index, in_backlog)\n        self._write_offset(self._offset)")],
                  ["test_C09_crash_while_forwarding_never_redispatches"])


if __name__ == "__main__":
    unittest.main()
