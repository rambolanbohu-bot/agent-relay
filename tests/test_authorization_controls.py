#!/usr/bin/env python3
"""RC15 candidate 4: the authorization/privacy tests can actually catch the defects.

Positive control: the SAME harnesses run against candidate 3's background.js
and content.js (from candidate/rc15/rc15-candidate-3-2ae459d.zip) must fail
on the original defects: unique-tab automatic binding, host tab_id binding,
content-script binding, and an observer started on page load.

Mutation tests: each mutant re-introduces one defect into a temporary copy
of the candidate-4 code; the named checks must fail.

Synthetic data only. Skipped when node or (for the positive control) the
candidate-3 ZIP is absent (e.g. inside a built release directory).
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
EXT = os.path.join(PKG, "transport", "extension")
C3_ZIP = os.path.join(PKG, "candidate", "rc15", "rc15-candidate-3-2ae459d.zip")


def run(harness, env_key, source, fast=True):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not available")
    env = dict(os.environ, **{env_key: source})
    if fast:
        env["HARNESS_ONLY"] = "auth"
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
                           "  activation = { grant_id: \"auto\", generation: 0 };\n"
                           "  startCompletionWatch(activation, null);\n"
                           "  globalThis.__agentRelayDiag = function () {")],
                ["dormant_on_load_no_observer_no_message"])

    def test_m4a_background_revocation_on_navigation_removed(self):
        self.bg("m4a.js", [("      var why = grantMatchesUrl(g, url);\n      if (why !== \"ok\") revoke(k, why);",
                            "      void g; void url;")],
                ["T16_navigation_to_another_site_ends_the_grant"])

    def test_m4b_content_revocation_removed(self):
        self.ct("m4b.js", [("  function deactivate() {\n    activation = null;",
                            "  function deactivate() {\n    return;\n    activation = null;")],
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
                 "new_chat_adopts_only_the_id_created_by_our_send_once"])

    def test_m6_content_grant_check_removed(self):
        self.ct("m6.js", [("  function grantOf(msg) {\n",
                           "  function grantOf(msg) {\n    return activation || { grant_id: msg.grant_id, generation: msg.generation };\n")],
                ["unauthorized_read_refused", "T18b_commands_after_revoke_refused_without_reading"])

    def test_m7_reply_complete_sender_check_removed(self):
        self.bg("m7.js", [("  var v = verifyContentSender(msg, sender);\n  if (v.error)",
                           "  var v = { g: grants.chatgpt || grants.muse, siteKey: grants.chatgpt ? \"chatgpt\" : \"muse\" };\n  if (!v.g)")],
                ["T23_T24_T25_T27_forged_stale_subframe_and_unrelated_replies_dropped"])


if __name__ == "__main__":
    unittest.main()
