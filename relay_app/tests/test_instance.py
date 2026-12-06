"""Single console and version checks at start-up (P0: an old and a new console ran together).

I01 what answers on the port: nothing / this Agent Relay / an older Agent Relay / another app
I02 start-up decision: same build + data folder -> "already running"; another application ->
    left alone; an unidentifiable process -> left alone; an Agent Relay -> stopped only
    after the user agrees
I03 only command lines that run relay_app count as Agent Relay
I04 the page knows the build it came from (stale-page banner)
"""
import http.server
import json
import os
import socket
import sys
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from relay_app import instance, server  # noqa: E402


def free():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def run(handler):
    port = free()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port


def handler(routes):
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            code, body = routes.get(self.path, (404, b"{}"))
            self.send_response(code)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    return H


class Tests(unittest.TestCase):
    def test_I01_probe(self):
        self.assertEqual(instance.probe(free())[0], "none")
        me = instance.build_info("/data")
        srv, port = run(handler({"/api/version": (200, json.dumps(me).encode())}))
        self.assertEqual(instance.probe(port), ("relay", me))
        srv.shutdown()
        srv, port = run(handler({"/api/state": (200, b"{}")}))
        self.assertEqual(instance.probe(port)[0], "old_relay")
        srv.shutdown()
        srv, port = run(handler({"/api/version": (200, b"<html>radar</html>")}))
        self.assertEqual(instance.probe(port)[0], "other")
        srv.shutdown()

    def decide(self, kind, info, cmd, answer):
        stops = []
        with mock.patch.object(instance, "probe", return_value=(kind, info)), \
                mock.patch.object(instance, "listener_pid", return_value=4242), \
                mock.patch.object(instance, "command_line", return_value=cmd), \
                mock.patch.object(instance, "stop", side_effect=stops.append), \
                mock.patch.object(instance, "wait_free", return_value=True):
            out = server._port_free_or_resolved(os.path.abspath("/data"), 8770, lambda q: answer)
        return out, stops

    def test_I02_decisions(self):
        me = instance.build_info("/data")
        self.assertEqual(self.decide("relay", dict(me), "py -m relay_app", True), ("running", []))
        self.assertEqual(self.decide("other", {}, "python -m au_deals_radar", True), (False, []))
        old = dict(me, build="000000000000", sha="7c82eaa")
        self.assertEqual(self.decide("relay", old, "node something.js", True), (False, []))
        self.assertEqual(self.decide("relay", old, "py -3 -m relay_app", False), (False, []))
        self.assertEqual(self.decide("relay", old, "py -3 -m relay_app", True), (True, [4242]))
        self.assertEqual(self.decide("relay", dict(me, data_dir="/other"), "py -m relay_app", False), (False, []))
        self.assertEqual(self.decide("old_relay", {"sha": "old"}, "python -m relay_app --port 8770", True),
                         (True, [4242]))

    def test_I03_is_relay(self):
        for c in ("python -m relay_app", '"C:\\Python311\\python.exe" -3 -m relay_app --port 8770',
                  "python C:\\x\\agent-relay\\relay_app\\__main__.py"):
            self.assertTrue(instance.is_relay(c), c)
        for c in (None, "", "python -m au_deals_radar", "node server.js", "python -m relay_apps"):
            self.assertFalse(instance.is_relay(c), c)

    def test_I05_real_second_start(self):
        """A real console runs; starting the same version on the same folder again starts nothing."""
        import tempfile
        import time
        d = tempfile.mkdtemp(prefix="relay-i-")
        port = free()
        threading.Thread(target=server.serve, args=(d, port, False), daemon=True).start()
        for _ in range(100):
            if instance.probe(port, timeout=1)[0] == "relay":
                break
            time.sleep(0.1)
        kind, info = instance.probe(port)
        self.assertEqual((kind, info["data_dir"], info["build"]), ("relay", os.path.abspath(d), instance.code_hash()))
        self.assertEqual(server.serve(d, port, False), 0)          # "already running", no second process
        other = tempfile.mkdtemp(prefix="relay-j-")
        self.assertEqual(server.serve(other, port, False, ask=lambda q: False), 1)   # user said no: untouched
        self.assertEqual(instance.probe(port)[0], "relay")

    def test_I04_page_build(self):
        with open(os.path.join(server.STATIC, "index.html"), encoding="utf-8") as f:
            self.assertIn('window.RELAY_BUILD = "__RELAY_BUILD__"', f.read())
        self.assertEqual(len(instance.code_hash()), 12)


if __name__ == "__main__":
    unittest.main()
