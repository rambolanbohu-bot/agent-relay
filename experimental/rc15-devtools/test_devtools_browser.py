"""Controlled test browser (W9 option A): every refusal reason and connect mode. SIMULATED.

The operating system is replaced by FakePlatform; the real-Chrome counterpart is
test_real_browser_lifecycle.py (opt-in). Nothing here is Windows real-machine evidence.
"""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

import devtools_browser as b
from devtools_diagnostics import check_pages
from devtools_session import DevToolsSession, DevToolsUnavailable, connect_flags, create_dedicated_profile
from fake_mcp import EXT_ID, FakeClient

PID, CREATE, PORT, WS = 4242, "20261202T101010.000000Z", 51234, "/devtools/browser/abc-123"
SESSION = "0123456789abcdef0123456789abcdef"
EXE = sys.executable  # any existing file; the platform reports it as the browser executable


class FakePlatform:
    def __init__(self, profile):
        self.procs = {PID: {"exe": EXE, "create": CREATE,
                            "cmdline": "chrome --user-data-dir=%s --remote-debugging-port=0 %s%s"
                                       % (profile, b.SESSION_SWITCH, SESSION)}}
        self.ports = {PORT: [("127.0.0.1", PID)]}
        self.terminated = []

    def proc_info(self, pid):
        return self.procs.get(pid)

    def listeners(self, port):
        return list(self.ports.get(port, []))

    clients = ()

    def devtools_clients(self, port):
        return list(self.clients)

    def browser_processes(self, profile):
        self.asked_profile = profile
        return 1

    def terminate(self, pid, force=False):
        self.terminated.append(pid)
        self.procs.pop(pid, None)


def good_probe(port):
    return "ws://127.0.0.1:%d%s" % (port, WS)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rc15-browser-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.profile = b.verify_profile(create_dedicated_profile(os.path.join(self.tmp, "profile")))
        self.platform = FakePlatform(self.profile)
        self.started = time.time() - 5
        self.write_port_file(PORT, WS)
        self.write_lease()

    def write_port_file(self, port, ws, mtime=None):
        path = os.path.join(self.profile, b.PORT_FILE)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("%s\n%s\n" % (port, ws))
        if mtime is not None:
            os.utime(path, (mtime, mtime))

    def write_lease(self, **change):
        lease = {"schema": b.LEASE_SCHEMA, "session": SESSION, "pid": PID, "create": CREATE,
                 "exe": os.path.realpath(EXE), "exe_sha256": "f" * 64, "profile": self.profile,
                 "port": PORT, "ws_path": WS, "started": self.started}
        lease.update(change)
        with open(os.path.join(self.profile, b.LEASE_NAME), "w", encoding="utf-8") as handle:
            json.dump(lease, handle)
        return lease

    def refused(self, reason, probe=good_probe, profile=None):
        with self.assertRaises(DevToolsUnavailable) as ctx:
            b.verify(profile or self.profile, self.platform, probe)
        self.assertEqual(ctx.exception.reason, reason)


class VerifyTests(Base):
    def test_the_launched_browser_is_accepted(self):
        lease = b.verify(self.profile, self.platform, good_probe)
        self.assertEqual((lease["pid"], lease["session"]), (PID, SESSION))

    def test_marker_alone_is_not_enough(self):
        os.remove(os.path.join(self.profile, b.LEASE_NAME))
        self.refused("no_browser_lease")

    def test_lease_fields(self):
        for change, reason in ((dict(profile=os.path.join(self.tmp, "other")), "lease_profile_mismatch"),
                               (dict(session="xyz"), "lease_session_invalid"),
                               (dict(pid="4242"), "lease_pid_invalid"),
                               (dict(pid=999), "browser_not_running"),
                               (dict(create="other"), "browser_pid_reused"),
                               (dict(exe=os.path.join(self.tmp, "chrome")), "browser_exe_mismatch"),
                               (dict(session="f" * 32), "browser_session_mismatch")):
            self.write_lease(**change)
            self.refused(reason)

    def test_forged_lease_for_a_chrome_without_our_session_switch(self):
        self.platform.procs[PID]["cmdline"] = "chrome --user-data-dir=%s --remote-debugging-port=0" % self.profile
        self.refused("browser_session_mismatch")

    def test_process_with_session_but_another_profile(self):
        self.platform.procs[PID]["cmdline"] = "chrome --user-data-dir=/elsewhere %s%s" % (b.SESSION_SWITCH, SESSION)
        self.refused("browser_profile_arg_mismatch")

    def test_stale_or_missing_or_malformed_port_file(self):
        self.write_port_file(PORT, WS, mtime=self.started - 3600)
        self.refused("port_file_stale_or_missing")
        os.remove(os.path.join(self.profile, b.PORT_FILE))
        self.refused("port_file_stale_or_missing")
        self.write_port_file("http://evil", WS)
        self.refused("port_file_stale_or_missing")

    def test_port_file_from_another_launch(self):
        self.write_port_file(PORT + 1, WS)
        self.refused("port_file_not_this_launch")
        self.write_port_file(PORT, "/devtools/browser/other")
        self.refused("port_file_not_this_launch")

    def test_port_listener_checks(self):
        self.platform.ports[PORT] = []
        self.refused("debug_port_not_listening")
        for addr in ("0.0.0.0", "::", "192.168.1.5"):
            self.platform.ports[PORT] = [(addr, PID)]
            self.refused("debug_port_not_loopback")
        self.platform.ports[PORT] = [("127.0.0.1", 7777)]
        self.refused("debug_port_owner_mismatch")
        self.platform.ports[PORT] = [("127.0.0.1", PID), ("::1", 7777)]
        self.refused("debug_port_owner_mismatch")
        self.platform.ports[PORT] = [("127.0.0.1", PID), ("::1", PID)]
        b.verify(self.profile, self.platform, good_probe)

    def test_endpoint_must_answer_with_this_browser(self):
        for answer in (None, "ws://127.0.0.1:%d/devtools/browser/other" % PORT,
                       "ws://10.0.0.1:%d%s" % (PORT, WS), "ws://127.0.0.1:%d%s" % (PORT + 1, WS)):
            self.refused("devtools_endpoint_mismatch", probe=lambda port, a=answer: a)


class ProfileTests(Base):
    def make_marked(self, *parts):
        path = os.path.join(self.tmp, *parts)
        os.makedirs(path)
        with open(os.path.join(path, ".agent-relay-test-profile"), "w", encoding="utf-8") as handle:
            json.dump({"schema": "agent-relay-test-profile-v1"}, handle)  # forged marker
        return path

    def test_daily_chrome_and_edge_profiles_are_refused_even_with_a_marker(self):
        for parts in (("Google", "Chrome", "User Data", "Default"), ("Microsoft", "Edge", "User Data", "Default"),
                      ("google-chrome",), ("chromium",)):
            path = self.make_marked(*parts) if parts[0] in ("Google", "Microsoft") else None
            if path is None:
                path = self.make_marked(".config", parts[0])
            with self.assertRaises(DevToolsUnavailable) as ctx:
                b.verify_profile(path)
            self.assertEqual(ctx.exception.reason, "profile_is_daily_browser_location", parts)

    def test_unmarked_relative_and_missing_directories_are_refused(self):
        bare = os.path.join(self.tmp, "bare")
        os.makedirs(bare)
        for path in (bare, "relative/profile", os.path.join(self.tmp, "missing")):
            with self.assertRaises(DevToolsUnavailable):
                b.verify_profile(path)

    @unittest.skipIf(os.name == "nt", "symlink creation needs privileges on Windows; junction covered below")
    def test_symlink_anywhere_on_the_path_is_refused(self):
        link = os.path.join(self.tmp, "link")
        os.symlink(self.tmp, link)
        for path in (os.path.join(link, "profile"),):
            with self.assertRaises(DevToolsUnavailable) as ctx:
                b.verify_profile(path)
            self.assertEqual(ctx.exception.reason, "profile_path_has_link")

    def test_reparse_point_attribute_means_junction(self):
        real_lstat = os.lstat

        class Stat:
            st_mode = 0o040755  # a directory, not a symlink: only the reparse attribute gives it away
            st_file_attributes = b.FILE_ATTRIBUTE_REPARSE_POINT

        parent = os.path.dirname(self.profile)  # long-path form, as verify_profile walks it (not 8.3 tmp)
        with mock.patch.object(b.os, "name", "nt"), \
                mock.patch.object(b.os, "lstat", lambda p: Stat() if b._same_path(p, parent) else real_lstat(p)), \
                mock.patch.object(b, "_long_path", lambda p: p):
            self.assertTrue(b._is_link(parent))
            with self.assertRaises(DevToolsUnavailable) as ctx:
                b.verify_profile(self.profile)
            self.assertEqual(ctx.exception.reason, "profile_path_has_link")

    def test_path_resolving_elsewhere_is_refused(self):
        with mock.patch.object(b.os.path, "realpath", lambda p: os.path.join(self.tmp, "x")):
            with self.assertRaises(DevToolsUnavailable) as ctx:
                b.verify_profile(self.profile)
            self.assertEqual(ctx.exception.reason, "profile_path_resolves_elsewhere")


class ChromeTests(Base):
    def test_non_chrome_binaries_are_refused(self):
        script = os.path.join(self.tmp, "chrome")
        with open(script, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\nexec /usr/bin/true\n")
        for path, reason in (("chrome", "chrome_path_not_absolute"),
                             (sys.executable, "chrome_not_a_chrome_binary"),
                             (os.path.join(self.tmp, "msedge.exe"), "chrome_not_a_chrome_binary")):
            with self.assertRaises(DevToolsUnavailable) as ctx:
                b.verify_chrome(path)
            self.assertEqual(ctx.exception.reason, reason)
        if os.name != "nt":
            with self.assertRaises(DevToolsUnavailable) as ctx:
                b.verify_chrome(script)
            self.assertEqual(ctx.exception.reason, "chrome_is_a_script")

    @unittest.skipUnless(os.name == "nt", "Windows install-location rule")
    def test_windows_copy_outside_the_installed_location_is_refused(self):
        copy = os.path.join(self.tmp, "chrome.exe")
        shutil.copy(sys.executable, copy)
        with self.assertRaises(DevToolsUnavailable) as ctx:
            b.verify_chrome(copy)
        self.assertEqual(ctx.exception.reason, "chrome_not_installed_copy")


class CountTests(unittest.TestCase):
    def test_only_processes_of_this_profile_count(self):
        prof = r"C:\Users\t\agent-relay-acceptance\profile"
        self.assertEqual(b.count_mcp([(10, "node.exe"), (11, "python.exe"), (PID, "chrome.exe")], PID), 1)
        self.assertEqual(b.count_mcp([], PID), 0)
        chrome = [r'"chrome.exe" "--user-data-dir=%s" --remote-debugging-port=0' % prof,
                  r'"chrome.exe" "--user-data-dir=%s2"' % prof,  # sibling path
                  r'"chrome.exe" --type=renderer "--user-data-dir=%s"' % prof,
                  r'"chrome.exe" --user-data-dir=C:\Users\t\AppData\Local\Google\Chrome\User Data']
        self.assertEqual(b.count_browsers(chrome, prof), 1)
        self.assertEqual(b.count_browsers(chrome, prof.upper()), 1)  # Windows paths are case-insensitive


class StopTests(Base):
    def test_stop_ends_only_the_verified_browser_and_cleans_its_files(self):
        out = b.stop(self.profile, self.platform, wait=1, probe=good_probe)
        self.assertEqual(out, {"stopped": True, "pid": PID})
        self.assertEqual(self.platform.terminated, [PID])
        self.assertIsNone(b.read_lease(self.profile))
        self.assertTrue(os.path.isfile(os.path.join(self.profile, ".agent-relay-test-profile")))  # profile kept

    def test_stop_never_kills_an_unproven_process(self):
        self.platform.procs[PID]["cmdline"] = "chrome --user-data-dir=%s" % self.profile
        with self.assertRaises(DevToolsUnavailable):
            b.stop(self.profile, self.platform, wait=1, probe=good_probe)
        self.platform.procs[PID]["create"] = "reused"
        out = b.stop(self.profile, self.platform, wait=1, probe=good_probe)
        self.assertEqual(out["reason"], "already_gone")
        self.assertEqual(self.platform.terminated, [])

    def test_attachment_counts_clients_of_this_port(self):
        self.platform.clients = [(77, "node"), (78, "node"), (PID, "chrome")]
        self.assertEqual(b.attachment(b.read_lease(self.profile), self.platform),
                         {"mcp_clients": 2, "devtools_clients": 2, "browser_processes": 1})
        # Always the verified lease path (Windows CI: the caller's 8.3 short path counted 0 browsers)
        self.assertEqual(self.platform.asked_profile, self.profile)

    def test_public_identity_has_no_paths(self):
        ident = b.public_identity(b.read_lease(self.profile))
        self.assertEqual(set(ident), {"pid", "create_digest", "session_digest", "chrome_sha256_12", "port"})
        self.assertNotIn(self.tmp, json.dumps(ident))
        self.assertNotIn(SESSION, json.dumps(ident))


class ConnectModeTests(Base):
    def verifier(self, calls):
        def verify(profile):
            calls.append(profile)
            return b.verify(profile, self.platform, good_probe)
        return verify

    def session(self, calls, clients):
        def factory():
            clients.append(FakeClient())
            return clients[-1]
        return DevToolsSession("node", "entry.js", client_factory=factory, sleep=lambda s: None,
                               browser_profile=self.profile, browser_verify=self.verifier(calls))

    def test_connect_flags_are_internal_only(self):
        for kw in (dict(extra_flags=("--chromeArg=--no-sandbox",)), dict(dedicated_profile=self.profile)):
            with self.assertRaises(DevToolsUnavailable) as ctx:
                DevToolsSession("n", "e", browser_profile=self.profile, browser_verify=lambda p: {}, **kw)
            self.assertEqual(ctx.exception.reason, "connect_mode_takes_no_other_flags")
        flags = connect_flags(self.profile)
        self.assertEqual(flags[:2], ("--autoConnect", "--userDataDir=" + self.profile))
        self.assertFalse(any(f.startswith(("--browserUrl", "--wsEndpoint", "--chromeArg")) for f in flags))

    def test_unverified_browser_never_gets_an_mcp(self):
        self.write_lease(session="f" * 32)
        clients = []
        with self.assertRaises(DevToolsUnavailable) as ctx:
            self.session([], clients)
        self.assertEqual(ctx.exception.reason, "browser_identity_unverified:browser_session_mismatch")
        self.assertEqual(clients, [])

    def test_reconnect_reverifies_and_sends_nothing(self):
        calls, clients = [], []
        s = self.session(calls, clients)
        self.assertTrue(s.connect_mode)
        self.assertFalse(s.owns_relay_browser)
        s.start()
        self.assertEqual(check_pages(s, EXT_ID)["status"], "pass")
        clients[0]._alive = False  # MCP killed
        self.assertEqual(check_pages(s, EXT_ID)["status"], "pass")
        self.assertEqual(len(clients), 2)
        self.assertEqual(len(calls), 3)  # init, first spawn, respawn
        tools = {p["name"] for c in clients for m, p in c.calls if m == "tools/call"}
        self.assertLessEqual(tools, {"list_pages", "list_extensions"})  # observe only: nothing typed or sent
        self.assertEqual(self.platform.terminated, [])  # the browser is never touched
        s.close()
        self.assertEqual(self.platform.terminated, [])
        self.assertEqual(b.verify(self.profile, self.platform, good_probe)["pid"], PID)

    def test_a_restarted_browser_drops_the_live_mcp_and_reverifies(self):
        calls, clients = [], []
        s = self.session(calls, clients)
        s.start()
        s.call("list_pages")
        # Someone restarts the browser: new process, new port file. The live MCP (which upstream
        # would silently re-attach) is dropped; nothing is called on it again.
        self.platform.procs = {PID + 1: dict(self.platform.procs[PID])}
        self.platform.ports = {PORT + 1: [("127.0.0.1", PID + 1)]}
        self.write_port_file(PORT + 1, WS)
        with self.assertRaises(DevToolsUnavailable):
            s.call("list_pages")  # the old lease no longer verifies: no MCP spawned
        self.assertTrue(clients[0].closed)
        self.assertEqual(len(clients), 1)
        self.assertEqual(clients[0].tool_calls, 1)
        # The launcher's new lease for the new browser verifies; an operator reset reconnects.
        self.write_lease(pid=PID + 1, port=PORT + 1)
        s.reset()
        s.call("list_pages")
        self.assertEqual(len(clients), 2)

    def test_quick_check(self):
        lease = b.read_lease(self.profile)
        self.assertTrue(b.quick_check(self.profile, lease))
        self.write_port_file(PORT, "/devtools/browser/new")
        self.assertFalse(b.quick_check(self.profile, lease))
        self.write_port_file(PORT, WS)
        self.write_lease(session="e" * 32)
        self.assertFalse(b.quick_check(self.profile, lease))
        os.remove(os.path.join(self.profile, b.LEASE_NAME))
        self.assertFalse(b.quick_check(self.profile, lease))

    def test_reconnect_refused_when_browser_changed(self):
        calls, clients = [], []
        s = self.session(calls, clients)
        s.start()
        clients[0]._alive = False
        self.platform.procs[PID]["create"] = "replaced"  # same PID, different process
        with self.assertRaises(DevToolsUnavailable):
            s.call("list_pages")
        self.assertEqual(len(clients), 1)
        self.assertEqual(s.last_reason, "browser_identity_unverified:browser_pid_reused")

    def test_connect_mode_imports_nothing_that_sends(self):
        import devtools_session
        for module in (b, devtools_session):
            with open(module.__file__, encoding="utf-8") as handle:
                source = handle.read()
            for forbidden in ("orchestrator", "file_log", "native_host", "approvals", "relay_client"):
                self.assertNotIn("import " + forbidden, source)


if __name__ == "__main__":
    unittest.main()
