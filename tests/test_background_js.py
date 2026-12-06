#!/usr/bin/env python3
"""RC15 candidate 4 (P0-A / P0-B): the user-authorization contract of
transport/extension/background.js.

Runs tests/background_js_harness.js, which loads the REAL background.js with
a simulated Chrome (tabs, documents, frames, tab events, session storage that
outlives worker restarts, a native port) and mock pages that record every
message they receive. It checks, among others:
- no automatic binding: one ChatGPT / Muse tab, several tabs, a host tab_id,
  or a content script that talks never authorizes anything (T01-T05, T08);
- only the popup can grant; a grant routes to that tab and document only
  (T09-T13), provenance comes from the grant;
- reply_complete is relayed only for the relay's own send, from the granted
  top-frame document with the current generation, without text (T23-T27);
- revoke, tab close, navigation, chat switch, reload, worker restart, browser
  restart and extension reload end or re-verify a grant (T15-T22);
- nothing unauthorized is queued while the host is down; reconnect resends
  nothing (T28-T29).

A simulation of Chrome, not real Chrome: see tests/authorization_real.mjs.
"""

import json
import os
import shutil
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REQUIRED = ("T01_single_chatgpt_tab_unauthorized_send_refused", "T02_single_muse_tab_unauthorized_send_refused",
            "T03_several_same_site_tabs_all_refused", "T04_host_tab_id_is_not_an_authorization",
            "T05_unauthorized_page_message_dropped_and_binds_nothing", "T08_unauthorized_read_and_collect_refused",
            "T09_popup_grant_for_current_chatgpt_chat", "T10_popup_grant_for_current_muse_chat",
            "T11_send_goes_only_to_the_granted_chat", "T12_other_private_chat_tab_untouched",
            "T13_grant_alone_sends_nothing", "T15_closed_tab_no_automatic_rebind",
            "T16_navigation_to_another_site_ends_the_grant",
            "T17_switch_to_another_chat_in_the_same_tab_ends_the_grant",
            "T18_user_revoke_deactivates_the_page", "T19_answer_after_revoke_carries_no_page_text",
            "T20_worker_restart_restores_a_verified_grant", "T20b_worker_restart_refuses_an_unverifiable_grant",
            "T21_browser_restart_never_restores_an_authorization", "T22_extension_reload_invalidates_old_grants",
            "T23_session_mismatch_refused",
            "T23_T24_T25_T27_forged_stale_subframe_and_unrelated_replies_dropped",
            "T26_send_in_flight_at_revoke_is_reported_uncertain", "T26b_send_after_revoke_refused",
            "T27_only_the_reply_to_our_send_reaches_the_host_once_without_text",
            "T28_T29_nothing_unauthorized_queued_nothing_resent_after_reconnect",
            "popup_api_refuses_content_scripts")


def run_background_harness(source=None):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not available for background.js harness")
    env = dict(os.environ)
    if source:
        env["BG_SOURCE"] = source
    proc = subprocess.run([node, os.path.join(HERE, "background_js_harness.js")],
                          capture_output=True, text=True, timeout=180, env=env)
    try:
        return proc.returncode, json.loads(proc.stdout)
    except ValueError:
        raise AssertionError("harness did not print JSON: stdout=%r stderr=%r" % (proc.stdout, proc.stderr))


class TestBackgroundJs(unittest.TestCase):
    def test_harness_all_checks_pass(self):
        code, result = run_background_harness()
        failed = [c for c in result.get("checks", []) if not c.get("pass")]
        self.assertEqual(failed, [], "failing harness checks: %s" % failed)
        self.assertTrue(result.get("all_pass"), result)
        self.assertEqual(code, 0)
        names = {c["name"] for c in result["checks"]}
        self.assertEqual(set(REQUIRED) - names, set())


if __name__ == "__main__":
    unittest.main()
