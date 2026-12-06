"""Diagnostics against a simulated MCP server. Not real Chrome evidence."""
import io
import json
import unittest
from contextlib import redirect_stdout

import devtools_diagnose
import fake_mcp
from devtools_diagnostics import (EvidenceLeak, FIXED_SCRIPTS, check_dom, observe_reply_stability,
                                  soak, watch_service_worker,
                                  check_extension, check_network, check_pages,
                                  check_service_worker, collect, parse_console,
                                  parse_extensions, parse_network, parse_pages,
                                  parse_script_result, DOM_KEYS)
from devtools_redact import find_leaks
from devtools_session import DevToolsSession
from fake_mcp import EXT_ID, FakeClient, text


def session_for(client):
    session = DevToolsSession("n", "e", client_factory=lambda: client, sleep=lambda s: None)
    session.start()
    return session


class ParserTests(unittest.TestCase):
    def test_pages(self):
        pages, workers = parse_pages(fake_mcp.PAGES)
        self.assertEqual([p[0] for p in pages], [1, 2])
        self.assertEqual(workers[0][0], "sw-1")

    def test_pages_without_sw_section(self):
        pages, workers = parse_pages("## Pages\n1: about:blank [selected]")
        self.assertEqual((len(pages), workers), (1, []))

    def test_unparseable_is_rejected_not_guessed(self):
        for bad in ("garbage", "## Pages\nnot a page line"):
            with self.assertRaises(ValueError):
                parse_pages(bad)
        with self.assertRaises(ValueError):
            parse_network("## Network requests\nweird line")
        with self.assertRaises(ValueError):
            parse_extensions("## Extensions\nweird")

    def test_extensions(self):
        self.assertEqual(parse_extensions("## Extensions\nNo unpacked extensions found."), [])
        self.assertTrue(parse_extensions(fake_mcp.EXTENSIONS)[0]["enabled"])

    def test_console_and_network(self):
        self.assertEqual(len(parse_console(fake_mcp.PAGE_CONSOLE)), 2)
        self.assertEqual(parse_console("## Console messages\n<no console messages found>"), [])
        self.assertEqual(len(parse_network(fake_mcp.NETWORK)), 3)
        self.assertEqual(parse_network("## Network requests\nNo requests found."), [])

    def test_script_result_schema_enforced(self):
        good = parse_script_result(fake_mcp.DOM, DOM_KEYS)
        self.assertEqual(good["composer_count"], 1)
        extra = 'x\n```json\n{"composer_count":1,"cookie":"abc"}\n```'
        with self.assertRaises(ValueError):
            parse_script_result(extra, DOM_KEYS)
        wrong_type = fake_mcp.DOM.replace('"composer_count": 1', '"composer_count": "1"')
        with self.assertRaises(ValueError):
            parse_script_result(wrong_type, DOM_KEYS)
        with self.assertRaises(ValueError):
            parse_script_result(fake_mcp.DOM.replace('"composer_count": 1', '"composer_count": true'), DOM_KEYS)
        with self.assertRaises(ValueError):
            parse_script_result(fake_mcp.DOM.replace('"composer_count": 1', '"composer_count": 100001'), DOM_KEYS)


class CheckTests(unittest.TestCase):
    def test_pages_counts_by_class_only(self):
        result = check_pages(session_for(FakeClient()), EXT_ID)
        self.assertEqual(result["origin_classes"]["chatgpt"], 1)
        self.assertTrue(result["own_service_worker_listed"])
        self.assertFalse(result["ambiguous_chatgpt_tabs"])
        self.assertNotIn("PRIVATE", json.dumps(result))

    def test_two_chatgpt_tabs_flagged_ambiguous(self):
        pages = "## Pages\n1: https://chatgpt.com/a [selected]\n2: https://chatgpt.com/b"
        client = FakeClient(responses={"list_pages": text(pages)})
        self.assertTrue(check_pages(session_for(client), EXT_ID)["ambiguous_chatgpt_tabs"])

    def test_extension_states(self):
        self.assertEqual(check_extension(session_for(FakeClient()), EXT_ID)["status"], "pass")
        other = FakeClient(responses={"list_extensions": text(
            '## Extensions\nid=' + "a" * 32 + ' "Other" v1 Enabled')})
        self.assertEqual(check_extension(session_for(other), EXT_ID)["status"], "extension_missing")
        off = FakeClient(responses={"list_extensions": text(
            '## Extensions\nid=' + EXT_ID + ' "x" v1.0.2 Disabled')})
        self.assertEqual(check_extension(session_for(off), EXT_ID)["status"], "extension_disabled")
        none = FakeClient(tools=["list_pages"])
        self.assertEqual(check_extension(session_for(none), EXT_ID)["status"], "capability_missing")

    def test_service_worker_not_registered_host_signal(self):
        result = check_service_worker(session_for(FakeClient()), EXT_ID)
        self.assertEqual(result["status"], "pass")
        self.assertEqual(result["host_signal"], "native_host_not_registered")
        self.assertEqual(result["reconnect_attempts"], 1)
        self.assertEqual(result["runtime_state"], {"runtime_id_present": True, "native_api": True})

    def test_service_worker_not_listed_is_not_declared_failed(self):
        pages = "## Pages\n1: about:blank [selected]"
        client = FakeClient(responses={"list_pages": text(pages)})
        self.assertEqual(check_service_worker(session_for(client), EXT_ID)["status"], "not_listed")

    def test_service_worker_asleep_between_list_and_call(self):
        gone = {"content": [{"type": "text", "text": "Service worker sw-1 not found."}],
                "isError": True}
        client = FakeClient(responses={"evaluate_script": gone,
                                       "list_console_messages": gone})
        result = check_service_worker(session_for(client), EXT_ID)
        self.assertEqual(result["status"], "pass")
        self.assertEqual(result["runtime_state"], "unreadable")
        self.assertEqual(result["console"], "unreadable")

    def test_network_summary_has_no_urls(self):
        result = check_network(session_for(FakeClient()), 2, EXT_ID)
        self.assertEqual(result["by_origin"], {"chatgpt": 2, "other": 1})
        self.assertEqual(result["by_status"], {"2xx": 1, "4xx": 1, "failed_or_other": 1})
        self.assertNotIn("abc123secret", json.dumps(result))

    def test_dom_states(self):
        self.assertEqual(check_dom(session_for(FakeClient()), 2, "chatgpt")["reply_state"], "idle")
        client = FakeClient(responses={"evaluate_script": text(fake_mcp.dom_text(stop_present=True))})
        self.assertEqual(check_dom(session_for(client), 2, "chatgpt")["reply_state"], "streaming")
        client = FakeClient(responses={"evaluate_script": text(fake_mcp.dom_text(composer_count=0))})
        result = check_dom(session_for(client), 2, "muse")
        self.assertEqual(result["reply_state"], "composer_missing")
        self.assertTrue(result["observation_only"])
        self.assertEqual(check_dom(session_for(FakeClient()), 2, "gemini")["status"], "unsupported_site")

    def test_unparseable_response_gives_status_not_exception(self):
        client = FakeClient(responses={"list_network_requests": text("## Network requests\n???")})
        self.assertEqual(check_network(session_for(client), 2)["status"], "unparseable")


class PageChangeTests(unittest.TestCase):
    """DOM drift, rich composer, focus/visibility and generation signals."""

    def dom(self, **over):
        client = FakeClient(responses={"evaluate_script": text(fake_mcp.dom_text(**over))})
        return check_dom(session_for(client), 2, "chatgpt")

    def test_fallback_only_selectors_are_reported_as_drift(self):
        result = self.dom(composer_primary=False, send_primary=False, assistant_primary=False)
        self.assertEqual(result["selector_fallback_groups"],
                         ["composer", "send_button", "assistant_reply"])
        self.assertEqual(self.dom()["selector_fallback_groups"], [])

    def test_no_drift_reported_when_group_is_simply_absent(self):
        result = self.dom(composer_count=0, composer_primary=False, send_present=False,
                          send_primary=False, assistant_nodes=0, assistant_primary=False)
        self.assertEqual(result["selector_fallback_groups"], [])
        self.assertEqual(result["reply_state"], "composer_missing")

    def test_rich_text_and_multiple_composers(self):
        self.assertEqual(self.dom(composer_rich=True)["composer_kind"], "rich_contenteditable")
        self.assertEqual(self.dom()["composer_kind"], "textarea_or_other")
        self.assertEqual(self.dom(composer_count=0)["composer_kind"], "none")
        self.assertTrue(self.dom(composer_count=2)["ambiguous_composer"])

    def test_hidden_and_unfocused_page_is_observed_not_changed(self):
        result = self.dom(page_hidden=True, page_focused=False)
        self.assertEqual((result["page_hidden"], result["page_focused"]), (True, False))

    def test_send_button_states(self):
        result = self.dom(send_present=True, send_disabled=True)
        self.assertTrue(result["dom"]["send_disabled"])
        self.assertEqual(self.dom(stop_present=True)["reply_state"], "streaming")

    def test_unparseable_or_extra_keys_rejected(self):
        bad = fake_mcp.dom_text().replace('"page_focused": true', '"page_focused": true, "cookie": "x"')
        client = FakeClient(responses={"evaluate_script": text(bad)})
        self.assertEqual(check_dom(session_for(client), 2, "chatgpt")["status"], "unparseable")

    def stability(self, frames, samples=3):
        feed = iter(frames)
        client = FakeClient(responses={"evaluate_script": lambda a: text(next(feed))})
        return observe_reply_stability(session_for(client), 2, "chatgpt", samples=samples,
                                       sleep=lambda s: None)

    def test_reply_stability_states(self):
        same = [fake_mcp.reply_text()] * 3
        self.assertEqual(self.stability(same)["stability"], "stable")
        moving = [fake_mcp.reply_text(length=10), fake_mcp.reply_text(length=40),
                  fake_mcp.reply_text(length=90)]
        self.assertEqual(self.stability(moving)["stability"], "changing")
        same_len_new_text = [fake_mcp.reply_text(fingerprint=1), fake_mcp.reply_text(fingerprint=2),
                             fake_mcp.reply_text(fingerprint=2)]
        self.assertEqual(self.stability(same_len_new_text)["stability"], "changing")
        streaming = [fake_mcp.reply_text(), fake_mcp.reply_text(stop=True), fake_mcp.reply_text()]
        self.assertEqual(self.stability(streaming)["stability"], "streaming")

    def test_reply_stability_is_never_a_completion_verdict_and_stores_no_text(self):
        result = self.stability([fake_mcp.reply_text(fingerprint=777)] * 3)
        self.assertEqual(result["completion_signal"], "observation_only")
        self.assertNotIn("777", json.dumps(result))
        self.assertEqual(find_leaks(result), [])

    def test_reply_stability_request_validation(self):
        client = FakeClient()
        s = session_for(client)
        self.assertEqual(observe_reply_stability(s, 2, "gemini")["status"], "unsupported_request")
        self.assertEqual(observe_reply_stability(s, 2, "chatgpt", samples=1)["status"], "unsupported_request")

    def test_service_worker_flapping_and_storm_detection(self):
        pages = [fake_mcp.PAGES, "## Pages\n1: about:blank", fake_mcp.PAGES,
                 "## Pages\n1: about:blank", fake_mcp.PAGES]
        feed = iter(pages)
        storm = fake_mcp.SW_CONSOLE + "".join(
            "\nmsgid=%d [log] [agent-relay-adapter] reconnect attempt %d in 1000ms (x) (1 args)" % (9 + i, i)
            for i in range(6))
        client = FakeClient(responses={"list_pages": lambda a: text(next(feed)),
                                       "list_console_messages": text(storm)})
        result = watch_service_worker(session_for(client), EXT_ID, samples=5, sleep=lambda s: None)
        self.assertEqual((result["listed_samples"], result["listed_flips"]), (3, 4))
        self.assertTrue(result["flapping"])
        self.assertTrue(result["reconnect_storm"])
        self.assertEqual(result["last_host_signal"], "native_host_not_registered")

    def test_stable_worker_is_not_flapping(self):
        result = watch_service_worker(session_for(FakeClient()), EXT_ID, samples=4, sleep=lambda s: None)
        self.assertEqual((result["listed_flips"], result["flapping"]), (0, False))


class SoakTests(unittest.TestCase):
    def test_completes_and_reports_no_relay_effect(self):
        result = soak(session_for(FakeClient()), EXT_ID, samples=5, interval=0, sleep=lambda s: None)
        self.assertEqual((result["status"], result["ok_rounds"]), ("completed", 5))
        self.assertIs(result["relay_affected"], False)
        self.assertEqual(result["authority"], "none")

    def test_dead_server_degrades_to_a_stop_instead_of_retrying_forever(self):
        client = FakeClient(fail_after=0)
        session = DevToolsSession("n", "e", client_factory=lambda: client, max_restarts=0,
                                  sleep=lambda s: None)
        session.start()
        slept = []
        result = soak(session, EXT_ID, samples=50, interval=1, sleep=slept.append,
                      max_consecutive_failures=3)
        self.assertEqual((result["status"], result["reason"]), ("degraded_stop", "mcp_unavailable"))
        self.assertEqual(result["rounds"], 3)
        self.assertLessEqual(len(slept), 3)
        self.assertIs(result["relay_affected"], False)

    def test_transient_failure_recovers_and_counts(self):
        clients = [FakeClient(fail_after=2), FakeClient()]
        session = DevToolsSession("n", "e", client_factory=lambda: clients.pop(0),
                                  sleep=lambda s: None)
        session.start()
        result = soak(session, EXT_ID, samples=6, interval=0, sleep=lambda s: None)
        self.assertEqual(result["status"], "completed")
        self.assertGreaterEqual(result["mcp_unavailable_rounds"], 1)
        self.assertGreaterEqual(result["ok_rounds"], 4)


class CollectTests(unittest.TestCase):
    def test_full_report_is_leak_free_and_non_authoritative(self):
        report = collect(session_for(FakeClient()), EXT_ID, "simulated")
        self.assertEqual(report["authority"], "none")
        self.assertEqual(report["environment"], "simulated")
        self.assertEqual(find_leaks(report), [])
        blob = json.dumps(report)
        for private in ("PRIVATE", "abc123secret", "alice@example.com", "abcdefghijklmnop"):
            self.assertNotIn(private, blob)
        page = report["checks"]["chatgpt"][0]
        self.assertEqual(page["console"]["by_type"], {"error": 1, "issue": 1})
        self.assertEqual(len(page["console"]["error_fingerprints"]), 1)

    def test_single_page_snapshot_keeps_checks_consistent(self):
        client = FakeClient()
        report = collect(session_for(client), EXT_ID, "simulated")
        listed = [c for c in client.calls
                  if c[0] == "tools/call" and c[1]["name"] == "list_pages"]
        self.assertEqual(len(listed), 1)
        self.assertTrue(report["checks"]["pages"]["own_service_worker_listed"])
        self.assertTrue(report["checks"]["service_worker"]["worker_listed"])

    def test_environment_label_is_mandatory_and_validated(self):
        with self.assertRaises(ValueError):
            collect(session_for(FakeClient()), EXT_ID, "windows")
        with self.assertRaises(TypeError):
            collect(session_for(FakeClient()), EXT_ID)

    def test_one_failing_check_does_not_stop_the_others(self):
        client = FakeClient(responses={"list_extensions": text("## Extensions\n???")})
        report = collect(session_for(client), EXT_ID, "simulated")
        self.assertEqual(report["checks"]["extension"]["status"], "unparseable")
        self.assertEqual(report["checks"]["pages"]["status"], "pass")

    def test_transport_death_mid_collect_yields_statuses_not_exception(self):
        client = FakeClient(fail_after=1)
        session = DevToolsSession("n", "e", client_factory=lambda: client,
                                  max_restarts=0, sleep=lambda s: None)
        session.start()
        report = collect(session, EXT_ID, "simulated")
        statuses = {report["checks"][k]["status"] for k in ("extension", "service_worker")}
        self.assertEqual(statuses, {"unavailable"})

    def test_leak_in_evidence_blocks_collect(self):
        import devtools_diagnostics as dd
        original = dd.check_extension
        dd.check_extension = lambda s, e: {"status": "https://chatgpt.com/c/LEAK"}
        try:
            with self.assertRaises(EvidenceLeak):
                collect(session_for(FakeClient()), EXT_ID, "simulated")
        finally:
            dd.check_extension = original

    def test_collect_never_calls_mutating_tools(self):
        client = FakeClient()
        collect(session_for(client), EXT_ID, "simulated")
        used = {c[1]["name"] for c in client.calls if c[0] == "tools/call"}
        self.assertTrue(used <= {"list_pages", "list_extensions", "list_console_messages",
                                 "list_network_requests", "evaluate_script"})
        for call in client.calls:
            if call[0] == "tools/call" and call[1]["name"] == "evaluate_script":
                self.assertIn(call[1]["arguments"]["function"], FIXED_SCRIPTS.values())


class CliTests(unittest.TestCase):
    def args(self, **kw):
        base = dict(node="n", entry="e", extension_id=EXT_ID, environment="simulated",
                    out_dir=None, extra_flag=[])
        base.update(kw)
        return type("A", (), base)()

    def factory(self, client):
        return lambda node, entry, extra_flags=(): DevToolsSession(
            node, entry, extra_flags=extra_flags, client_factory=lambda: client,
            sleep=lambda s: None)

    def run_cli(self, args, factory):
        out = io.StringIO()
        code = devtools_diagnose.run(args, session_factory=factory, out=out)
        return code, out.getvalue()

    def test_success_prints_report(self):
        code, out = self.run_cli(self.args(), self.factory(FakeClient()))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["authority"], "none")

    def test_mcp_down_exits_2_without_traceback(self):
        def down(node, entry, extra_flags=()):
            return DevToolsSession(node, entry, extra_flags=extra_flags,
                                   client_factory=lambda: FakeClient(init_error="rpc_error"),
                                   sleep=lambda s: None)
        code, out = self.run_cli(self.args(), down)
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["status"], "unavailable")

    def test_forbidden_flag_exits_2(self):
        code, out = self.run_cli(self.args(extra_flag=["--autoConnect"]), DevToolsSession)
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["reason"], "forbidden_flag")

    def test_bad_extension_id_exits_2(self):
        code, _ = self.run_cli(self.args(extension_id="../x"), DevToolsSession)
        self.assertEqual(code, 2)

    def test_writes_evidence_file_name_only(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            code, out = self.run_cli(self.args(out_dir=d), self.factory(FakeClient()))
            self.assertEqual(code, 0)
            self.assertNotIn(d, out)
            self.assertEqual(json.loads(out)["status"], "written")


class HostSignalTests(unittest.TestCase):
    """Connect mode keeps one browser (and its worker console) across MCP sessions."""

    def signal(self, *lines):
        from devtools_diagnostics import _host_signal
        return _host_signal([l.lower() for l in lines])

    def test_latest_event_wins(self):
        nf = "[agent-relay-adapter] native host disconnected: Specified native messaging host not found."
        ok = "[agent-relay-adapter] native host connected"
        self.assertEqual(self.signal(nf, "reconnect attempt 1", ok), "native_host_connected")
        self.assertEqual(self.signal(ok, nf), "native_host_not_registered")
        self.assertEqual(self.signal(ok, "native host disconnected: Native host has exited."),
                         "native_host_disconnected")
        self.assertEqual(self.signal("reconnect attempt 1"), "no_signal")

    def test_only_lines_after_the_last_circuit_reset_count(self):
        nf = "native host disconnected: specified native messaging host not found."
        self.assertEqual(self.signal(nf, "native host circuit reset (operator)"), "no_signal")
        self.assertEqual(self.signal(nf, "native host circuit reset (install)", "native host connected"),
                         "native_host_connected")


if __name__ == "__main__":
    unittest.main()
