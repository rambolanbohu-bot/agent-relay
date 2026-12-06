"""RC15 experimental read-only Chrome DevTools MCP smoke test.

Run with an explicitly installed/pinned MCP entry point, in a disposable profile.
No attachment to existing browsers, no relay sends, no raw response persistence.
"""
import argparse
import json
import os
from pathlib import Path
import queue
import subprocess
import threading

FLAGS = ("--isolated", "--headless", "--categoryExtensions",
         "--no-usage-statistics", "--no-performance-crux")
REQUIRED = frozenset(("list_pages", "list_extensions"))

class ProbeError(Exception):
    pass

class StdioClient:
    def __init__(self, node, entry, timeout=30, flags=FLAGS):
        self.timeout = timeout
        self.next_id = 0
        self.messages = queue.Queue()
        env = os.environ.copy()
        env["CHROME_DEVTOOLS_MCP_NO_USAGE_STATISTICS"] = "1"
        self.proc = subprocess.Popen(
            [node, str(entry), *flags], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="strict", env=env,
            shell=False)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            for line in self.proc.stdout:
                self.messages.put(json.loads(line))
        except (ValueError, UnicodeError, OSError):
            pass
        finally:
            self.messages.put(None)

    def request(self, method, params=None, notify=False):
        message = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not notify:
            self.next_id += 1
            message["id"] = self.next_id
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()
        if notify:
            return None
        import time
        deadline = time.monotonic() + self.timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ProbeError("timeout")
            try:
                reply = self.messages.get(timeout=remaining)
            except queue.Empty:
                raise ProbeError("timeout") from None
            if reply is None:
                raise ProbeError("transport_closed")
            if not isinstance(reply, dict):
                raise ProbeError("invalid_response")
            if reply.get("id") != self.next_id:
                continue
            if reply.get("jsonrpc") != "2.0" or "error" in reply:
                raise ProbeError("rpc_error")
            if not isinstance(reply.get("result"), dict):
                raise ProbeError("invalid_response")
            return reply["result"]

    def alive(self):
        return self.proc.poll() is None

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        finally:
            self.proc.stdout.close()

def negotiate(client):
    """MCP initialize handshake. Raises ProbeError on an unknown protocol."""
    init = client.request("initialize", {
        "protocolVersion": "2025-03-26", "capabilities": {},
        "clientInfo": {"name": "agent-relay-rc15-probe", "version": "0.1.0"}})
    if init.get("protocolVersion") not in ("2025-03-26", "2025-06-18", "2025-11-25"):
        raise ProbeError("unsupported_protocol")
    client.request("notifications/initialized", notify=True)


def discover_tools(client):
    """Return the set of tool names, following tools/list pagination."""
    available = set()
    cursor = None
    seen = set()
    for _ in range(20):
        result = client.request("tools/list", {"cursor": cursor} if cursor else {})
        tools = result.get("tools")
        if not isinstance(tools, list):
            raise ProbeError("invalid_tool_catalog")
        available.update(t.get("name") for t in tools if isinstance(t, dict))
        cursor = result.get("nextCursor")
        if not cursor:
            break
        if not isinstance(cursor, str) or cursor in seen:
            raise ProbeError("invalid_tool_cursor")
        seen.add(cursor)
    else:
        raise ProbeError("tool_catalog_limit")
    return available


def probe(client):
    """Return status only; never return the page/extension response bodies."""
    negotiate(client)
    available = discover_tools(client)
    if not REQUIRED <= available:
        raise ProbeError("required_tools_missing")
    for name in sorted(REQUIRED):
        result = client.request("tools/call", {"name": name, "arguments": {}})
        if result.get("isError") or not isinstance(result.get("content"), list) or not result["content"]:
            raise ProbeError("tool_failed:" + name)
    return {"status": "pass", "checks": sorted(REQUIRED),
            "scope": "isolated_transport_smoke_only"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--node", required=True, type=Path)
    parser.add_argument("--entry", required=True, type=Path)
    args = parser.parse_args()
    client = None
    report = {"status": "fail", "scope": "isolated_transport_smoke_only"}
    try:
        node, entry = args.node.resolve(strict=True), args.entry.resolve(strict=True)
        if not node.is_file() or not entry.is_file():
            raise ProbeError("invalid_executable")
        client = StdioClient(str(node), entry)
        report = probe(client)
    except ProbeError as error:
        report["reason"] = str(error)
    except Exception:
        report["reason"] = "startup_or_transport_failure"
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                report = {"status": "fail", "reason": "cleanup_failed",
                          "scope": "isolated_transport_smoke_only"}
    print(json.dumps(report))
    return 0 if report["status"] == "pass" else 1

if __name__ == "__main__":
    raise SystemExit(main())
