"""RC15 controlled test browser: a Chrome whose lifetime is independent of the MCP server.

W9 (approved option A). The relay Chrome is started by THIS launcher, detached from every
Python and MCP process, on a verified dedicated test profile with a random loopback debugging
port. Chrome DevTools MCP only *connects* to it (see devtools_session, connect mode), so MCP can
start, crash, hang or restart without closing the relay browser. Stopping the browser is a
separate, explicit operation (``stop``).

Identity of "our" browser is never taken from a marker file. A launch writes a lease into the
profile (session id, PID, process creation token, executable, port) and passes the session id on
Chrome's command line. ``verify`` re-checks, from the operating system, that:
  * the profile path is the dedicated test profile, with no symlink/junction anywhere on it and
    nothing resolving into a daily Chrome/Edge profile;
  * the PID is alive, was created at the recorded time (no PID reuse), runs the recorded
    executable, and its command line carries this profile and this session id;
  * DevToolsActivePort is fresh (written after this launch) and names the leased port;
  * that port is a LISTEN socket on loopback only, owned by exactly that PID;
  * /json/version on 127.0.0.1:<port> answers with the browser's WebSocket path.
Anything that cannot be confirmed is refused. Nothing here sends, resends or approves anything.
"""
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.request

from devtools_session import DevToolsUnavailable, _refuse_daily_profile, check_dedicated_profile

LEASE_NAME = ".agent-relay-browser-lease.json"
LEASE_SCHEMA = "agent-relay-test-browser-lease-v1"
PORT_FILE = "DevToolsActivePort"
SESSION_SWITCH = "--agent-relay-session="
CHROME_NAMES = ("chrome.exe", "chrome", "chromium", "chromium-browser")
LOOPBACK = ("127.0.0.1", "::1")
WINDOWS_CHROME_ROOTS = ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")
FILE_ATTRIBUTE_REPARSE_POINT = 0x400
_CHILDREN = {}  # pid -> Popen, so a launcher that is also the stopper can reap its own child


def _refuse(reason):
    raise DevToolsUnavailable(reason)


# --- operating-system facts (injectable for tests) ---------------------------------------
class LinuxPlatform:
    def proc_info(self, pid):
        try:
            exe = os.readlink("/proc/%d/exe" % pid)
            with open("/proc/%d/cmdline" % pid, "rb") as handle:
                cmd = handle.read().replace(b"\0", b" ").decode("utf-8", "replace")
            with open("/proc/%d/stat" % pid, "r", encoding="ascii") as handle:
                create = handle.read().rsplit(")", 1)[1].split()[19]  # starttime (clock ticks)
        except (OSError, IndexError, ValueError):
            return None
        return {"exe": exe, "cmdline": cmd, "create": create}

    def _sockets(self, wanted):
        """[(address, pid)] for /proc/net/tcp{,6} rows where wanted(state, local, remote) gives the
        address to report (or None)."""
        inodes = {}
        for name, family in (("/proc/net/tcp", 4), ("/proc/net/tcp6", 6)):
            try:
                with open(name, "r", encoding="ascii") as handle:
                    rows = handle.read().splitlines()[1:]
            except OSError:
                continue
            for row in rows:
                parts = row.split()
                local, remote = parts[1].split(":"), parts[2].split(":")
                hit = wanted(parts[3], (_hex_addr(local[0], family), int(local[1], 16)),
                             (_hex_addr(remote[0], family), int(remote[1], 16)))
                if hit is not None:
                    inodes[parts[9]] = hit
        owners = []
        if not inodes:
            return owners
        for pid in (p for p in os.listdir("/proc") if p.isdigit()):
            try:
                fds = os.listdir("/proc/%s/fd" % pid)
            except OSError:
                continue
            for fd in fds:
                try:
                    target = os.readlink("/proc/%s/fd/%s" % (pid, fd))
                except OSError:
                    continue
                m = re.fullmatch(r"socket:\[(\d+)\]", target)
                if m and m.group(1) in inodes:
                    owners.append((inodes[m.group(1)], int(pid)))
        return sorted(set(owners))

    def listeners(self, port):
        return self._sockets(lambda st, local, remote: local[0] if st == "0A" and local[1] == port else None)

    def devtools_clients(self, port):
        """[(pid, executable name)] holding an ESTABLISHED connection TO this debug port."""
        rows = self._sockets(lambda st, local, remote: remote[0] if st == "01" and remote[1] == port else None)
        out = []
        for _addr, pid in rows:
            info = self.proc_info(pid)
            out.append((pid, os.path.basename(info["exe"]).lower() if info else "?"))
        return sorted(set(out))

    def cmdlines(self, names):
        """Command lines of processes whose executable basename is in ``names``."""
        out = []
        for pid in (p for p in os.listdir("/proc") if p.isdigit()):
            info = self.proc_info(int(pid))
            if info and os.path.basename(info["exe"]).lower() in names:
                out.append(info["cmdline"])
        return out

    def browser_processes(self, profile):
        return count_browsers(self.cmdlines(CHROME_NAMES), profile)

    def terminate(self, pid, force=False):
        import signal
        os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)


def _hex_addr(hexaddr, family):
    raw = bytes.fromhex(hexaddr)
    if family == 4:
        return ".".join(str(b) for b in raw[::-1])
    words = [raw[i:i + 4][::-1] for i in range(0, 16, 4)]
    ip = b"".join(words)
    if ip == b"\0" * 15 + b"\1":
        return "::1"
    if ip == b"\0" * 16:
        return "::"
    return ip.hex()


class WindowsPlatform:
    """Fixed CIM / NetTCPIP queries; the only interpolated values are integers."""

    def _ps(self, script):
        done = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                              capture_output=True, text=True, timeout=60)
        out = (done.stdout or "").strip()
        if done.returncode != 0 or not out:
            return None
        try:
            return json.loads(out)
        except ValueError:
            return None

    def proc_info(self, pid):
        data = self._ps(
            "$p = Get-CimInstance Win32_Process -Filter 'ProcessId=%d'; if ($p) { "
            "[pscustomobject]@{exe=$p.ExecutablePath; cmdline=$p.CommandLine; "
            "create=$p.CreationDate.ToUniversalTime().ToString('o')} | ConvertTo-Json -Compress }" % int(pid))
        if not isinstance(data, dict) or not data.get("exe"):
            return None
        return {"exe": data["exe"], "cmdline": data.get("cmdline") or "", "create": data.get("create")}

    def listeners(self, port):
        data = self._ps(
            "@(Get-NetTCPConnection -State Listen -LocalPort %d -ErrorAction SilentlyContinue | "
            "ForEach-Object { [pscustomobject]@{a=$_.LocalAddress; p=[int]$_.OwningProcess} }) | "
            "ConvertTo-Json -Compress" % int(port))
        rows = data if isinstance(data, list) else ([data] if isinstance(data, dict) else [])
        return sorted({(r.get("a"), r.get("p")) for r in rows if isinstance(r, dict)})

    def cmdlines(self, name):
        # Fixed process name only; paths are filtered in Python.
        assert name == "chrome.exe"
        # No double quotes in the script: they would have to survive powershell.exe -Command quoting.
        data = self._ps("@(Get-CimInstance Win32_Process | Where-Object { $_.Name -eq '%s' } | "
                        "ForEach-Object { [pscustomobject]@{c=[string]$_.CommandLine} }) | "
                        "ConvertTo-Json -Compress" % name)
        rows = data if isinstance(data, list) else ([data] if isinstance(data, dict) else [])
        return [r["c"] for r in rows if isinstance(r, dict) and isinstance(r.get("c"), str)]

    def devtools_clients(self, port):
        data = self._ps(
            "@(Get-NetTCPConnection -State Established -RemotePort %d -ErrorAction SilentlyContinue | "
            "ForEach-Object { $q = Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue; "
            "[pscustomobject]@{p=[int]$_.OwningProcess; n=[string]$q.ProcessName} }) | "
            "ConvertTo-Json -Compress" % int(port))
        rows = data if isinstance(data, list) else ([data] if isinstance(data, dict) else [])
        return sorted({(r.get("p"), (r.get("n") or "?").lower() + ".exe") for r in rows if isinstance(r, dict)})

    def browser_processes(self, profile):
        return count_browsers(self.cmdlines("chrome.exe"), profile)

    def terminate(self, pid, force=False):
        # Without /F taskkill asks the windows to close (Chrome saves its profile); /F is the fallback.
        subprocess.run(["taskkill.exe", "/PID", str(int(pid)), "/T"] + (["/F"] if force else []),
                       capture_output=True, timeout=60)


def _mentions(cmdline, switch, profile):
    """``switch=<profile>`` as one argument (quoted or not), not a longer sibling path."""
    low, needle = cmdline.lower(), (switch + profile).lower()
    start = low.find(needle)
    while start >= 0:
        end = start + len(needle)
        if end == len(low) or low[end] in ' "':
            return True
        start = low.find(needle, start + 1)
    return False


def count_mcp(clients, browser_pid=None):
    """Node processes attached to THIS browser's debug port. Counting connections, not command
    lines: chrome-devtools-mcp renames its process title on Linux, and another tool's MCP on another
    browser is not attached to this port."""
    return sum(1 for pid, name in clients if pid != browser_pid and name.startswith("node"))


def count_browsers(cmdlines, profile):
    """Chrome main processes on THIS profile (child processes carry --type=)."""
    return sum(1 for c in cmdlines if "--type=" not in c and _mentions(c, "--user-data-dir=", profile))


def default_platform():
    return WindowsPlatform() if os.name == "nt" else LinuxPlatform()


# --- paths -------------------------------------------------------------------------------
def _same_path(a, b):
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def _long_path(path):
    """Windows: expand 8.3 short names (C:\\Users\\RUNNER~1) so they are not mistaken for a link."""
    if os.name != "nt":
        return path
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    n = ctypes.windll.kernel32.GetLongPathNameW(path, buf, len(buf))
    return buf.value if 0 < n < len(buf) else path


def _is_link(path):
    if os.path.islink(path):
        return True
    if os.name == "nt":
        try:
            if getattr(os.lstat(path), "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                return True  # junctions and other reparse points
        except OSError:
            return False
        isjunction = getattr(os.path, "isjunction", None)
        return bool(isjunction and isjunction(path))
    return False


def verify_profile(path):
    """The dedicated test profile, reached without any symlink/junction, outside daily profiles."""
    profile = check_dedicated_profile(path)  # absolute, marker, not a daily location (textually)
    profile = _long_path(os.path.abspath(profile))
    probe = profile
    while True:
        if os.path.lexists(probe) and _is_link(probe):
            _refuse("profile_path_has_link")
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    real = _long_path(os.path.realpath(profile))
    if not _same_path(real, profile):
        _refuse("profile_path_resolves_elsewhere")
    _refuse_daily_profile(real)
    return profile


def verify_chrome(path):
    """An installed Chrome binary (not Edge, not a wrapper script, not a user-writable copy on Windows)."""
    if not isinstance(path, str) or not os.path.isabs(path):
        _refuse("chrome_path_not_absolute")
    real = _long_path(os.path.realpath(path))
    if not os.path.isfile(real) or os.path.basename(real).lower() not in CHROME_NAMES:
        _refuse("chrome_not_a_chrome_binary")
    if os.name == "nt":
        allowed = [os.path.join(os.environ[k], "Google", "Chrome", "Application")
                   for k in WINDOWS_CHROME_ROOTS if os.environ.get(k)]
        if not any(_same_path(os.path.dirname(real), a) for a in allowed):
            _refuse("chrome_not_installed_copy")
    else:
        with open(real, "rb") as handle:
            if handle.read(2) == b"#!":
                _refuse("chrome_is_a_script")
    digest = hashlib.sha256()
    with open(real, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return {"path": real, "sha256": digest.hexdigest()}


# --- lease ------------------------------------------------------------------------------
def _lease_path(profile):
    return os.path.join(profile, LEASE_NAME)


def read_lease(profile):
    try:
        with open(_lease_path(profile), "r", encoding="utf-8") as handle:
            lease = json.load(handle)
    except (OSError, ValueError):
        return None
    return lease if isinstance(lease, dict) and lease.get("schema") == LEASE_SCHEMA else None


def _read_port_file(profile):
    path = os.path.join(profile, PORT_FILE)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            lines = [l.strip() for l in handle.read().splitlines() if l.strip()]
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    if len(lines) < 2 or not lines[0].isdigit() or not lines[1].startswith("/devtools/browser/"):
        return None
    port = int(lines[0])
    if not 0 < port < 65536:
        return None
    return {"port": port, "ws_path": lines[1], "mtime": mtime}


def _probe_json_version(port, timeout=5):
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/json/version" % port, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    return data.get("webSocketDebuggerUrl") if isinstance(data, dict) else None


def verify(profile, platform=None, probe=_probe_json_version):
    """Return the lease if the browser is provably THIS launch's browser; else raise."""
    platform = platform or default_platform()
    profile = verify_profile(profile)
    lease = read_lease(profile)
    if lease is None:
        _refuse("no_browser_lease")
    if not _same_path(lease.get("profile", ""), profile):
        _refuse("lease_profile_mismatch")
    if not re.fullmatch(r"[0-9a-f]{32}", str(lease.get("session", ""))):
        _refuse("lease_session_invalid")
    pid = lease.get("pid")
    if not isinstance(pid, int) or pid <= 0:
        _refuse("lease_pid_invalid")
    info = platform.proc_info(pid)
    if info is None:
        _refuse("browser_not_running")
    if info.get("create") != lease.get("create"):
        _refuse("browser_pid_reused")
    if not _same_path(_long_path(os.path.realpath(info.get("exe") or "")), lease.get("exe", "")):
        _refuse("browser_exe_mismatch")
    cmd = info.get("cmdline") or ""
    if SESSION_SWITCH + lease["session"] not in cmd:
        _refuse("browser_session_mismatch")
    if not any(_mentions(cmd, "--user-data-dir=", p) for p in {profile, lease["profile"]}):
        _refuse("browser_profile_arg_mismatch")
    port_file = _read_port_file(profile)
    if port_file is None or port_file["mtime"] < float(lease.get("started", 0)) - 2:
        _refuse("port_file_stale_or_missing")
    if (port_file["port"], port_file["ws_path"]) != (lease.get("port"), lease.get("ws_path")):
        _refuse("port_file_not_this_launch")
    listening = platform.listeners(port_file["port"])
    if not listening:
        _refuse("debug_port_not_listening")
    if any(addr not in LOOPBACK for addr, _ in listening):
        _refuse("debug_port_not_loopback")
    if {owner for _, owner in listening} != {pid}:
        _refuse("debug_port_owner_mismatch")
    ws = probe(port_file["port"])
    if not isinstance(ws, str) or not ws.endswith(lease["ws_path"]) or \
            not ws.startswith(("ws://127.0.0.1:%d/" % port_file["port"], "ws://localhost:%d/" % port_file["port"])):
        _refuse("devtools_endpoint_mismatch")
    return lease


def quick_check(profile, lease):
    """Cheap per-call test (no OS queries): the lease and DevToolsActivePort on disk are still the
    ones verify() accepted. A browser restarted by anyone (new lease, or a new port file) fails it,
    so the caller drops its MCP connection and re-runs the full verify before reconnecting."""
    current = read_lease(profile)
    port_file = _read_port_file(profile)
    if current is None or port_file is None:
        return False
    keys = ("session", "pid", "create", "port", "ws_path")
    return all(current.get(k) == lease.get(k) for k in keys) and \
        (port_file["port"], port_file["ws_path"]) == (lease.get("port"), lease.get("ws_path"))


def start(chrome, profile, headless=False, extension_dir=None, no_sandbox=False, platform=None,
          timeout=30, clock=time.time):
    """Launch the controlled browser detached from this process. Refuses if one is running."""
    platform = platform or default_platform()
    profile = verify_profile(profile)
    exe = verify_chrome(chrome)
    old = read_lease(profile)
    if old is not None:
        try:
            verify(profile, platform)
        except DevToolsUnavailable:
            pass  # stale lease: replaced below
        else:
            _refuse("browser_already_running")
    for name in (PORT_FILE, LEASE_NAME):
        try:
            os.remove(os.path.join(profile, name))
        except FileNotFoundError:
            pass
    session = secrets.token_hex(16)
    args = [exe["path"], "--user-data-dir=" + profile, "--remote-debugging-port=0",
            SESSION_SWITCH + session, "--no-first-run", "--no-default-browser-check"]
    if headless:
        args.append("--headless=new")
    if no_sandbox and os.name != "nt":
        args.append("--no-sandbox")  # Linux CI / root containers only
    if extension_dir:
        ext = os.path.abspath(extension_dir)
        if not os.path.isfile(os.path.join(ext, "manifest.json")):
            _refuse("extension_dir_invalid")
        args += ["--load-extension=" + ext, "--disable-features=DisableLoadExtensionCommandLineSwitch"]
    started = clock()
    kwargs = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        kwargs["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(args, **kwargs)
    _CHILDREN[proc.pid] = proc
    deadline = clock() + timeout
    port_file = None
    while clock() < deadline:
        if proc.poll() is not None:
            _refuse("browser_exited_at_start(profile_in_use?)")
        port_file = _read_port_file(profile)
        if port_file and port_file["mtime"] >= started - 2:
            break
        time.sleep(0.2)
    else:
        _terminate_quietly(platform, proc.pid)
        _refuse("port_file_not_written")
    info = platform.proc_info(proc.pid)
    if info is None:
        _refuse("browser_not_running")
    lease = {"schema": LEASE_SCHEMA, "session": session, "pid": proc.pid, "create": info["create"],
             "exe": exe["path"], "exe_sha256": exe["sha256"], "profile": profile,
             "port": port_file["port"], "ws_path": port_file["ws_path"], "started": started}
    tmp = _lease_path(profile) + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(lease, handle, indent=2, sort_keys=True)
    os.replace(tmp, _lease_path(profile))
    try:
        verify(profile, platform)
    except DevToolsUnavailable:
        _terminate_quietly(platform, proc.pid)
        raise
    return lease


def _terminate_quietly(platform, pid):
    try:
        platform.terminate(pid, force=True)
    except Exception:
        pass


def stop(profile, platform=None, wait=15, probe=_probe_json_version):
    """Explicit cleanup: end ONLY the verified browser of this lease, then remove lease and port file."""
    platform = platform or default_platform()
    profile = verify_profile(profile)
    lease = read_lease(profile)
    if lease is None:
        return {"stopped": False, "reason": "no_browser_lease"}
    try:
        verify(profile, platform, probe)
    except DevToolsUnavailable as error:
        if error.reason in ("browser_not_running", "browser_pid_reused"):
            _cleanup_files(profile)
            return {"stopped": False, "reason": "already_gone"}
        raise  # someone else's process / unconfirmed: never kill it
    platform.terminate(lease["pid"])
    start_wait = time.time()
    deadline, forced = start_wait + wait, False
    while time.time() < deadline:
        if not forced and time.time() - start_wait > wait / 2:
            if _is_same_process(platform, lease):  # re-checked: never force-kill a reused PID
                platform.terminate(lease["pid"], force=True)
            forced = True
        child = _CHILDREN.get(lease["pid"])
        if child is not None and child.poll() is not None:
            _CHILDREN.pop(lease["pid"], None)
        if not _is_same_process(platform, lease):
            break
        time.sleep(0.3)
    else:
        return {"stopped": False, "reason": "browser_did_not_exit"}
    _cleanup_files(profile)
    return {"stopped": True, "pid": lease["pid"]}


def _is_same_process(platform, lease):
    info = platform.proc_info(lease["pid"])
    return info is not None and info.get("create") == lease["create"]


def _cleanup_files(profile):
    for name in (LEASE_NAME, PORT_FILE):
        try:
            os.remove(os.path.join(profile, name))
        except FileNotFoundError:
            pass


def attachment(lease, platform=None):
    """Who is attached right now: MCP (node) clients on the debug port, all DevTools clients,
    and Chrome main processes on the lease's profile. Numbers only. The profile is always the
    VERIFIED path from the lease: a caller's spelling (e.g. a Windows 8.3 short name) would not
    match Chrome's command line and would silently count 0."""
    platform = platform or default_platform()
    profile = lease["profile"]
    clients = platform.devtools_clients(lease["port"])
    return {"mcp_clients": count_mcp(clients, lease["pid"]),
            "devtools_clients": sum(1 for pid, _ in clients if pid != lease["pid"]),
            "browser_processes": platform.browser_processes(profile)}


def public_identity(lease):
    """Evidence-safe identity: no paths, short digests only."""
    return {"pid": lease["pid"],
            "create_digest": hashlib.sha256(str(lease["create"]).encode()).hexdigest()[:12],
            "session_digest": hashlib.sha256(lease["session"].encode()).hexdigest()[:12],
            "chrome_sha256_12": lease.get("exe_sha256", "")[:12], "port": lease["port"]}


def main(argv=None):
    """Operator CLI (w_harness wraps it with evidence): start | status | stop."""
    import argparse
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("start")
    p.add_argument("--chrome", required=True)
    p.add_argument("--profile", required=True)
    p.add_argument("--headless", action="store_true")
    p.add_argument("--no-sandbox", action="store_true", help="Linux CI/root containers only; ignored on Windows")
    sub.add_parser("status").add_argument("--profile", required=True)
    sub.add_parser("stop").add_argument("--profile", required=True)
    args = parser.parse_args(argv)
    try:
        if args.cmd == "start":
            out = public_identity(start(args.chrome, args.profile, headless=args.headless,
                                       no_sandbox=args.no_sandbox))
        elif args.cmd == "status":
            lease = verify(args.profile)
            out = dict(public_identity(lease), verified=True, **attachment(lease))
        else:
            out = stop(args.profile)
    except DevToolsUnavailable as error:
        print(json.dumps({"refused": error.reason}))
        return 2
    print(json.dumps(out, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
