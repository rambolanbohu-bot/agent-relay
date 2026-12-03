"""W3 root-cause regressions (simulated MCP; NOT real Chrome evidence).

The page lines below are copied from chrome-devtools-mcp 1.15.0 output
measured in cloud Linux headless Chrome 151 (see README, "W3 lifecycle"):
upstream prints "<id>: <title> (<url>)" for titled pages, which the old
parser rejected, and the first list_pages of a session is the call that
launches Chrome, so a single sample taken then raced the worker start.
"""
import json
import unittest

from devtools_diagnostics import (MAX_SETTLE_SECONDS, check_pages, check_service_worker, collect,
                                  observe_service_worker, parse_pages)
from devtools_redact import find_leaks
from devtools_session import DevToolsSession, DevToolsUnavailable, build_flags
from fake_mcp import EXT_ID, FakeClient, text

SW = "## Extension Service Workers\nsw-1: chrome-extension://" + EXT_ID + "/background.js"
BLANK = "## Pages\n1: about:blank [selected]"
# Measured verbatim (port replaced).
MEASURED_TITLED = ("## Pages\n1: about:blank\n2: t (http://127.0.0.1:41234/a) [selected]\n" + SW)
CHAT = ("## Pages\n1: about:blank\n"
        "2: ChatGPT - Secret (draft) plan for Alice (https://chatgpt.com/c/PRIVATE-ID) [selected]\n"
        "3: Muse (https://muse.ai/x) isolatedContext=ctx webauthn=ctap2/usb\n"
        "## Extension Pages\n4: Options (chrome-extension://" + EXT_ID + "/options.html)\n" + SW)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


def session_for(client):
    session = DevToolsSession("n", "e", client_factory=lambda: client, sleep=lambda s: None)
    session.start()
    return session


def sequence(*bodies):
    """list_pages answers in order, repeating the last one."""
    state = {"n": 0}

    def handler(arguments):
        body = bodies[min(state["n"], len(bodies) - 1)]
        state["n"] += 1
        return body if isinstance(body, dict) else text(body)
    return handler, state


class TitledPageParserTests(unittest.TestCase):
    def test_measured_titled_line_parses(self):
        pages, workers = parse_pages(MEASURED_TITLED)
        self.assertEqual(pages, [(1, "about:blank"), (2, "http://127.0.0.1:41234/a")])
        self.assertEqual(workers[0][0], "sw-1")

    def test_titles_with_spaces_parens_and_labels(self):
        pages, _ = parse_pages(CHAT)
        self.assertEqual([p[1] for p in pages], ["about:blank", "https://chatgpt.com/c/PRIVATE-ID",
                                                 "https://muse.ai/x",
                                                 "chrome-extension://" + EXT_ID + "/options.html"])

    def test_title_text_never_reaches_evidence(self):
        client = FakeClient(responses={"list_pages": text(CHAT)})
        report = collect(session_for(client), EXT_ID, "simulated")
        blob = json.dumps(report)
        for private in ("Secret", "Alice", "draft", "PRIVATE-ID", "Options"):
            self.assertNotIn(private, blob)
        self.assertEqual(find_leaks(report), [])

    def test_still_rejects_unknown_layouts(self):
        for bad in ("## Pages\n1: two words", "## Pages\n1: Title (not a url)", "## Pages\nx: about:blank"):
            with self.assertRaises(ValueError):
                parse_pages(bad)

    def test_old_defect_titled_page_made_worker_unparseable(self):
        # Before the fix this was {"status": "unparseable"} -> W3 FAIL with a real tab open.
        client = FakeClient(responses={"list_pages": text(MEASURED_TITLED)})
        self.assertEqual(check_service_worker(session_for(client), EXT_ID)["status"], "pass")

    def test_page_kinds_separate_internal_web_extension_and_worker(self):
        pages = check_pages(session_for(FakeClient(responses={"list_pages": text(CHAT)})), EXT_ID)
        self.assertEqual(pages["page_kinds"], {"browser_internal": 1, "web_page": 2, "extension_page": 1})
        self.assertEqual(pages["service_workers"], {"own": 1, "other": 0})
        self.assertFalse(pages["only_internal_pages"])
        blank = check_pages(session_for(FakeClient(responses={"list_pages": text(BLANK)})), EXT_ID)
        self.assertTrue(blank["only_internal_pages"])
        self.assertEqual(blank["service_workers"], {"own": 0, "other": 0})


class LaunchErrorTests(unittest.TestCase):
    def test_profile_in_use_is_a_fixed_reason_without_the_path(self):
        upstream = text("The browser is already running for C:\\Users\\bob\\rc15\\profile. Use --isolated "
                        "to run multiple browser instances.", error=True)
        client = FakeClient(responses={"list_pages": upstream})
        session = session_for(client)
        for check in (check_pages, check_service_worker):
            result = check(session, EXT_ID)
            self.assertEqual(result, {"status": "unavailable", "reason": "profile_in_use"})
        summary, snap = observe_service_worker(session, EXT_ID, 30, sleep=lambda s: None)
        self.assertEqual((summary["worker_state"], summary["reason"], summary["polls"], snap),
                         ("unavailable", "profile_in_use", 1, None))  # no retry loop
        self.assertNotIn("bob", json.dumps(summary))

    def test_launch_crash_is_not_reported_as_unparseable(self):
        crash = text("Protocol error (Target.setDiscoverTargets): Target closed\nCause: ", error=True)
        session = session_for(FakeClient(responses={"list_pages": crash}))
        self.assertEqual(check_service_worker(session, EXT_ID)["reason"], "browser_launch_failed")


class BoundedWorkerObservationTests(unittest.TestCase):
    def test_late_worker_is_found_in_the_same_session(self):
        handler, calls = sequence(BLANK, BLANK, BLANK + "\n" + SW)
        clock = Clock()
        summary, snap = observe_service_worker(session_for(FakeClient(responses={"list_pages": handler})),
                                               EXT_ID, 30, interval=1.0, sleep=clock.sleep, clock=clock)
        self.assertEqual(summary["worker_state"], "active")
        self.assertEqual((summary["polls"], summary["first_listed_after_seconds"]), (3, 2.0))
        self.assertEqual(calls["n"], 3)

    def test_never_listed_is_not_observed_and_bounded(self):
        handler, calls = sequence(BLANK)
        clock = Clock()
        summary, _ = observe_service_worker(session_for(FakeClient(responses={"list_pages": handler})),
                                            EXT_ID, 10, interval=1.0, sleep=clock.sleep, clock=clock)
        self.assertEqual(summary["worker_state"], "not_observed")
        self.assertLessEqual(clock.t, 10)
        self.assertLessEqual(calls["n"], 11)

    def test_listed_then_gone_in_the_same_browser_is_suspended(self):
        handler, _ = sequence(BLANK + "\n" + SW, BLANK)
        clock = Clock()
        session = session_for(FakeClient(responses={"list_pages": handler}))
        summary, _ = observe_service_worker(session, EXT_ID, 10, sleep=clock.sleep, clock=clock)
        self.assertEqual(summary["worker_state"], "active")
        again, _ = observe_service_worker(session, EXT_ID, 3, sleep=clock.sleep, clock=clock)
        self.assertEqual(again["worker_state"], "suspended")
        report = collect(session, EXT_ID, "simulated", settle_seconds=3, sleep=clock.sleep, clock=clock)
        sw = report["checks"]["service_worker"]
        self.assertEqual((sw["status"], sw["worker_state"]), ("not_listed", "suspended"))  # still not PASS

    def test_new_browser_forgets_the_previous_worker(self):
        handler, _ = sequence(BLANK + "\n" + SW, BLANK)
        clients = [FakeClient(responses={"list_pages": handler}), FakeClient(responses={"list_pages": text(BLANK)})]
        session = DevToolsSession("n", "e", client_factory=lambda: clients.pop(0), sleep=lambda s: None)
        session.start()
        clock = Clock()
        observe_service_worker(session, EXT_ID, 3, sleep=clock.sleep, clock=clock)
        self.assertTrue(session.worker_seen)
        session.close()
        session.start()  # a new MCP server launches a new Chrome
        again, _ = observe_service_worker(session, EXT_ID, 3, sleep=clock.sleep, clock=clock)
        self.assertEqual(again["worker_state"], "not_observed")

    def test_listed_but_runtime_unreachable(self):
        client = FakeClient(responses={"list_pages": text(BLANK + "\n" + SW),
                                       "evaluate_script": text("Service worker sw-1 not found.", error=True)})
        clock = Clock()
        summary, _ = observe_service_worker(session_for(client), EXT_ID, 10, sleep=clock.sleep, clock=clock)
        self.assertEqual(summary["worker_state"], "listed_unresponsive")

    def test_window_is_capped(self):
        handler, calls = sequence(BLANK)
        clock = Clock()
        summary, _ = observe_service_worker(session_for(FakeClient(responses={"list_pages": handler})),
                                            EXT_ID, 10 ** 6, interval=1.0, sleep=clock.sleep, clock=clock)
        self.assertEqual(summary["window_seconds"], MAX_SETTLE_SECONDS)
        self.assertLessEqual(clock.t, MAX_SETTLE_SECONDS)

    def test_old_defect_single_sample_at_launch_vs_settled_collect(self):
        handler, _ = sequence(BLANK, BLANK + "\n" + SW)
        old = collect(session_for(FakeClient(responses={"list_pages": handler})), EXT_ID, "simulated")
        self.assertEqual(old["checks"]["service_worker"]["status"], "not_listed")  # the W3 symptom
        handler, _ = sequence(BLANK, BLANK + "\n" + SW)
        clock = Clock()
        new = collect(session_for(FakeClient(responses={"list_pages": handler})), EXT_ID, "simulated",
                      settle_seconds=20, sleep=clock.sleep, clock=clock)
        sw = new["checks"]["service_worker"]
        self.assertEqual((sw["status"], sw["worker_listed"], sw["worker_state"]), ("pass", True, "active"))
        self.assertEqual(new["authority"], "none")

    def test_settled_collect_never_turns_not_listed_into_pass(self):
        handler, _ = sequence(BLANK)
        clock = Clock()
        report = collect(session_for(FakeClient(responses={"list_pages": handler})), EXT_ID, "simulated",
                         settle_seconds=5, sleep=clock.sleep, clock=clock)
        sw = report["checks"]["service_worker"]
        self.assertEqual((sw["status"], sw["worker_state"]), ("not_listed", "not_observed"))
        self.assertNotIn("worker_listed", sw)


class RelayBrowserKeptOnTimeoutTests(unittest.TestCase):
    """W9 finding E2: a hung MCP server must not be terminated when its Chrome is the relay browser."""

    def make(self, dedicated):
        from devtools_probe import ProbeError
        state = {"calls": 0}
        client = FakeClient()
        original = client.request

        def request(method, params=None, notify=False):
            if method == "tools/call":
                state["calls"] += 1
                if state["calls"] == 1:
                    raise ProbeError("timeout")
            return original(method, params, notify)
        client.request = request
        made = []

        def factory():
            made.append(1)
            return client
        session = DevToolsSession("n", "e", client_factory=factory, sleep=lambda s: None)
        session.owns_relay_browser = dedicated
        session.start()
        return session, client, made

    def test_timeout_keeps_the_process_when_it_owns_the_relay_browser(self):
        session, client, made = self.make(True)
        self.assertEqual(check_pages(session, EXT_ID), {"status": "unavailable", "reason": "timeout"})
        self.assertFalse(client.closed)          # relay browser not closed
        self.assertEqual(session.state, "degraded")
        self.assertEqual(check_pages(session, EXT_ID)["status"], "pass")  # same process recovered
        self.assertEqual((len(made), session.state), (1, "ready"))

    def test_isolated_sessions_keep_the_old_recovery(self):
        session, client, made = self.make(False)
        self.assertEqual(check_pages(session, EXT_ID)["status"], "unavailable")
        self.assertTrue(client.closed)

    def test_dedicated_profile_sessions_own_the_relay_browser(self):
        import tempfile
        from devtools_session import create_dedicated_profile
        with tempfile.TemporaryDirectory() as tmp:
            prof = create_dedicated_profile(tmp + "/p")
            self.assertTrue(DevToolsSession("n", "e", dedicated_profile=prof).owns_relay_browser)
        self.assertFalse(DevToolsSession("n", "e").owns_relay_browser)


class LaunchUrlRefusedTests(unittest.TestCase):
    def test_chrome_arg_must_be_a_switch(self):
        for bad in ("--chromeArg=https://chatgpt.com", "--chromeArg=about:blank", "--chromeArg=x"):
            with self.assertRaises(DevToolsUnavailable) as ctx:
                build_flags((bad,))
            self.assertEqual(ctx.exception.reason, "chrome_arg_not_a_switch")
        self.assertIn("--chromeArg=--no-sandbox", build_flags(("--chromeArg=--no-sandbox",)))


if __name__ == "__main__":
    unittest.main()
