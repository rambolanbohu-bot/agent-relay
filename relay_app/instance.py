"""Which Agent Relay is running, and a safe start when an older one still holds the port.

- build_info(): the git commit of this checkout (read from .git without needing git.exe)
  and a short hash of the console's own code and page files, so a page or a process from an
  older version is recognised.
- probe(port): what answers on 127.0.0.1:<port>: this build, another Agent Relay build
  (old ones have /api/state but no /api/version), something else, or nothing.
- listener_pid(port) / command_line(pid): Windows only (netstat / PowerShell CIM). Only a
  process whose command line runs relay_app is ever offered for stopping; other
  applications (e.g. other local services) are never touched.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)


def git_sha(repo=REPO):
    git = os.path.join(repo, ".git")
    try:
        if os.path.isfile(git):                                 # worktree: "gitdir: <path>"
            git = open(git, encoding="utf-8").read().split(":", 1)[1].strip()
        head = open(os.path.join(git, "HEAD"), encoding="utf-8").read().strip()
        if not head.startswith("ref:"):
            return head[:12]
        ref = head[4:].strip()
        p = os.path.join(git, *ref.split("/"))
        if os.path.isfile(p):
            return open(p, encoding="utf-8").read().strip()[:12]
        for line in open(os.path.join(git, "packed-refs"), encoding="utf-8"):
            if line.strip().endswith(" " + ref):
                return line.split()[0][:12]
    except (OSError, IndexError):
        pass
    return "unknown"


def code_hash():
    h = hashlib.sha256()
    for root in (HERE, os.path.join(HERE, "static")):
        for n in sorted(os.listdir(root)):
            if n.endswith((".py", ".js", ".html")):
                with open(os.path.join(root, n), "rb") as f:
                    h.update(n.encode() + b"\0" + f.read())
    return h.hexdigest()[:12]


def build_info(data_dir=None):
    return {"app": "agent-relay", "sha": git_sha(), "build": code_hash(), "pid": os.getpid(),
            "data_dir": os.path.abspath(data_dir) if data_dir else None, "started": time.time()}


def probe(port, timeout=2):
    """('none' | 'relay' | 'old_relay' | 'other', info)."""
    base = "http://127.0.0.1:%d" % port
    try:
        r = urllib.request.urlopen(base + "/api/version", timeout=timeout)
        info = json.load(r)
        if info.get("app") == "agent-relay":
            return "relay", info
        return "other", {}
    except urllib.error.HTTPError as e:
        try:                                                      # older Agent Relay: no /api/version
            urllib.request.urlopen(base + "/api/state", timeout=timeout)
            return "old_relay", {"sha": "older than V2 P0", "status": e.code}
        except Exception:
            return "other", {}
    except ValueError:                                            # answers, but not as Agent Relay
        return "other", {}
    except OSError:
        return "none", {}


def listener_pid(port):
    if sys.platform != "win32":
        return None
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[3].upper() == "LISTENING" and re.search(r"[:.]%d$" % port, parts[1]):
            return int(parts[4])
    return None


def command_line(pid):
    if sys.platform != "win32" or not pid:
        return None
    try:
        cmd = ["powershell", "-NoProfile", "-Command",
               "(Get-CimInstance Win32_Process -Filter 'ProcessId=%d').CommandLine" % int(pid)]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=15).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def is_relay(cmdline):
    return bool(cmdline) and re.search(r"(-m\s+relay_app\b|relay_app[\\/]__main__\.py)", cmdline) is not None


def stop(pid):
    """Stop ONE verified Agent Relay process (its own child processes, e.g. the MCP server,
    included). Chrome and its pages are not touched: Chrome is not a child of Agent Relay."""
    subprocess.run(["taskkill", "/PID", str(int(pid)), "/T", "/F"], capture_output=True, timeout=20)


def wait_free(port, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        if probe(port, timeout=1)[0] == "none":
            return True
        time.sleep(0.5)
    return False
