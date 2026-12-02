"""Session lifecycle, isolation guard, allowlist, reconnect. Simulated transport."""
import unittest

from devtools_session import (DevToolsSession, DevToolsUnavailable, OBSERVE_TOOLS,
                              build_flags)
from fake_mcp import FakeClient


def make(factory, **kw):
    kw.setdefault("sleep", lambda s: None)
    return DevToolsSession("node", "entry.js", client_factory=factory, **kw)


class FlagGuardTests(unittest.TestCase):
    def test_isolation_always_present(self):
        flags = build_flags()
        for needed in ("--isolated", "--headless", "--no-usage-statistics",
                       "--redactNetworkHeaders"):
            self.assertIn(needed, flags)

    def test_attach_and_profile_flags_refused(self):
        for bad in ("--autoConnect", "--browserUrl=http://127.0.0.1:9222",
                    "--wsEndpoint=ws://x", "--userDataDir=C:\\Users\\me",
                    "--no-isolated", "--isolated=false", "-u",
                    "--allowUnrestrictedPaths", "--categoryInput"):
            with self.assertRaises(DevToolsUnavailable, msg=bad) as ctx:
                build_flags((bad,))
            self.assertEqual(ctx.exception.reason, "forbidden_flag")

    def test_unknown_extra_flag_refused(self):
        with self.assertRaises(DevToolsUnavailable) as ctx:
            build_flags(("--somethingElse",))
        self.assertEqual(ctx.exception.reason, "unlisted_flag")

    def test_listed_extras_accepted(self):
        self.assertIn("--executablePath=/x/chrome",
                      build_flags(("--executablePath=/x/chrome",)))


class LifecycleTests(unittest.TestCase):
    def test_start_discovers_capabilities(self):
        client = FakeClient()
        session = make(lambda: client)
        caps = session.start()
        self.assertEqual(caps["state"], "ready")
        self.assertTrue(caps["extensions"] and caps["console"] and caps["network"])
        self.assertEqual(caps["observe_tools_missing"], [])
        self.assertTrue(caps["mutating_tools_exposed_by_server"])
        self.assertFalse(caps["mutating_tools_callable"])

    def test_missing_extension_category_detected(self):
        client = FakeClient(tools=[t for t in FakeClient().tools if t != "list_extensions"])
        caps = make(lambda: client).start()
        self.assertFalse(caps["extensions"])
        self.assertIn("list_extensions", caps["observe_tools_missing"])

    def test_handshake_failure_is_contained(self):
        session = make(lambda: FakeClient(init_error="rpc_error"))
        with self.assertRaises(DevToolsUnavailable) as ctx:
            session.start()
        self.assertEqual(ctx.exception.reason, "rpc_error")
        self.assertEqual(session.state, "degraded")

    def test_factory_crash_is_contained(self):
        def boom():
            raise FileNotFoundError("C:\\secret\\path\\node.exe")
        session = make(boom)
        with self.assertRaises(DevToolsUnavailable) as ctx:
            session.start()
        self.assertEqual(ctx.exception.reason, "startup_or_transport_failure")
        self.assertNotIn("secret", str(ctx.exception))

    def test_close_is_idempotent_and_closes_client(self):
        client = FakeClient()
        session = make(lambda: client)
        session.start()
        session.close()
        session.close()
        self.assertTrue(client.closed)
        self.assertEqual(session.state, "stopped")

    def test_context_manager_closes(self):
        client = FakeClient()
        with make(lambda: client) as session:
            self.assertEqual(session.state, "ready")
        self.assertTrue(client.closed)


class AllowlistTests(unittest.TestCase):
    def setUp(self):
        self.client = FakeClient()
        self.session = make(lambda: self.client)
        self.session.start()

    def test_mutating_tools_never_reach_server(self):
        for name in ("click", "fill", "type_text", "press_key", "navigate_page",
                     "install_extension", "evaluate_script", "take_snapshot",
                     "get_network_request", "get_console_message"):
            with self.assertRaises(DevToolsUnavailable, msg=name) as ctx:
                self.session.call(name, {})
            self.assertEqual(ctx.exception.reason, "tool_not_allowed")
        self.assertEqual([c for c in self.client.calls if c[0] == "tools/call"], [])

    def test_observe_tools_pass_through(self):
        for name in sorted(OBSERVE_TOOLS):
            self.assertFalse(self.session.call(name, {})["is_error"])

    def test_arbitrary_script_refused(self):
        with self.assertRaises(DevToolsUnavailable) as ctx:
            self.session.call_fixed_script("() => document.cookie", page_id=1)
        self.assertEqual(ctx.exception.reason, "script_not_allowed")

    def test_fixed_script_requires_target(self):
        from devtools_diagnostics import FIXED_SCRIPTS
        with self.assertRaises(DevToolsUnavailable) as ctx:
            self.session.call_fixed_script(FIXED_SCRIPTS["dom_state_chatgpt"])
        self.assertEqual(ctx.exception.reason, "script_target_missing")

    def test_fixed_script_page_call_does_not_wait_for_dom(self):
        from devtools_diagnostics import FIXED_SCRIPTS
        self.session.call_fixed_script(FIXED_SCRIPTS["dom_state_chatgpt"], page_id=2)
        args = [c for c in self.client.calls if c[0] == "tools/call"][-1][1]["arguments"]
        self.assertEqual(args["pageId"], 2)
        self.assertIs(args["waitForStableDom"], False)

    def test_tool_error_is_observation_not_failure(self):
        client = FakeClient(responses={"list_pages": {
            "content": [{"type": "text", "text": "Service worker sw-1 not found."}],
            "isError": True}})
        session = make(lambda: client)
        session.start()
        self.assertTrue(session.call("list_pages")["is_error"])
        self.assertEqual(session.state, "ready")


class ReconnectTests(unittest.TestCase):
    def test_reconnects_after_transport_death_then_recovers(self):
        clients = [FakeClient(fail_after=1), FakeClient()]
        sleeps = []
        session = DevToolsSession("n", "e", client_factory=lambda: clients.pop(0),
                                  sleep=sleeps.append)
        session.start()
        session.call("list_pages")
        with self.assertRaises(DevToolsUnavailable) as ctx:
            session.call("list_pages")
        self.assertEqual(ctx.exception.reason, "transport_closed")
        self.assertEqual(session.state, "degraded")
        self.assertFalse(session.call("list_pages")["is_error"])
        self.assertEqual(session.state, "ready")
        self.assertEqual(sleeps, [1.0])

    def test_circuit_opens_after_bounded_restarts(self):
        def factory():
            raise OSError("no browser")
        session = DevToolsSession("n", "e", client_factory=factory, max_restarts=2,
                                  sleep=lambda s: None)
        session._client, session.state = None, "degraded"
        with self.assertRaises(DevToolsUnavailable) as ctx:
            session.call("list_pages")
        self.assertEqual(ctx.exception.reason, "circuit_open")
        self.assertEqual(session.state, "unavailable")
        with self.assertRaises(DevToolsUnavailable) as again:
            session.call("list_pages")
        self.assertEqual(again.exception.reason, "circuit_open")

    def test_reset_closes_circuit(self):
        calls = {"n": 0}

        def factory():
            calls["n"] += 1
            if calls["n"] <= 2:
                raise OSError("down")
            return FakeClient()
        session = DevToolsSession("n", "e", client_factory=factory, max_restarts=2,
                                  sleep=lambda s: None)
        session.state = "degraded"
        with self.assertRaises(DevToolsUnavailable):
            session.call("list_pages")
        session.reset()
        self.assertFalse(session.call("list_pages")["is_error"])

    def test_dead_process_triggers_restart_before_call(self):
        first, second = FakeClient(), FakeClient()
        clients = [first, second]
        session = DevToolsSession("n", "e", client_factory=lambda: clients.pop(0),
                                  sleep=lambda s: None)
        session.start()
        first._alive = False
        self.assertFalse(session.call("list_pages")["is_error"])
        self.assertTrue(first.closed)


if __name__ == "__main__":
    unittest.main()
