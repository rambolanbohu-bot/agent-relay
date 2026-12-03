"""RC15 Chrome DevTools MCP session manager (observe-only).

Wraps the upstream Chrome DevTools MCP server (not re-implemented here) with:
  * lifecycle: start / close / bounded reconnect with a circuit breaker;
  * isolation guard: refuses flags that attach to an existing browser or
    profile; always passes --isolated;
  * observe-only tool allowlist: anything that could click, type, navigate,
    install or run arbitrary script is refused before it reaches the server;
  * failure containment: every failure becomes a fixed reason identifier
    (``DevToolsUnavailable``). Nothing here imports the relay core, and the
    relay core never imports this module, so an MCP outage cannot affect the
    ChatGPT/Muse relay.

Evidence from this module can never authorise a resend, completion or
approval. See README.md (Gates 4 and 5).
"""
import json
import os
import threading
import time

from devtools_probe import (FLAGS, ProbeError, StdioClient, discover_tools,
                            negotiate)

# Read-only upstream tools. evaluate_script is reachable only through
# call_fixed_script() with the constants in devtools_diagnostics.
OBSERVE_TOOLS = frozenset((
    "list_pages", "list_extensions",
    "list_console_messages", "list_network_requests"))
SCRIPT_TOOL = "evaluate_script"

# Flags that would attach to / reuse a real browser or profile, or relax
# upstream path restrictions. Matched on the flag name before '='.
FORBIDDEN_FLAGS = frozenset((
    "--autoconnect", "--auto-connect", "--browserurl", "--browser-url", "-u",
    "--wsendpoint", "--ws-endpoint", "--wsheaders", "--ws-headers",
    "--userdatadir", "--user-data-dir", "--no-isolated", "--isolated=false",
    "--allowunrestrictedpaths", "--allow-unrestricted-paths",
    "--categorypwa", "--category-pwa", "--categorynetworkmocks",
    "--category-network-mocks", "--categoryinput", "--categorywebauthn"))
# --chromeArg passes a raw Chrome switch. These would re-point Chrome at a real
# profile or open a debugging port that other software could attach to.
FORBIDDEN_CHROME_SWITCHES = ("user-data-dir", "profile-directory", "remote-debugging",
                             "remote-allow-origins", "disable-site-isolation",
                             "disable-web-security", "headless=old")
# Extra flags a caller may add. Only these names are accepted.
ALLOWED_EXTRA_FLAGS = frozenset((
    "--executablepath", "--chromearg", "--idletimeout", "--viewport"))
BASE_FLAGS = tuple(FLAGS) + ("--redactNetworkHeaders",)

STATES = ("stopped", "ready", "degraded", "unavailable")


class DevToolsUnavailable(Exception):
    """Raised with a fixed reason identifier; never carries browser data."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _flag_name(flag):
    return str(flag).split("=", 1)[0].lower()


PROFILE_MARKER = ".agent-relay-test-profile"
# Locations of real browser profiles. A dedicated test profile may never be
# inside one of these, whatever marker file it carries.
DAILY_PROFILE_MARKERS = (
    "google/chrome", "google/chrome beta", "google/chrome sxs", "chromium/user data",
    "application support/google/chrome", "application support/chromium",
    ".config/google-chrome", ".config/chromium", "microsoft/edge", "bravesoftware",
    "/snap/chromium", "user data/default")


def create_dedicated_profile(path):
    """Create an empty directory marked as a disposable test profile.
    Refuses existing non-empty directories and real browser profile paths."""
    path = os.path.abspath(path)
    _refuse_daily_profile(path)
    if os.path.exists(path) and os.listdir(path):
        raise DevToolsUnavailable("profile_directory_not_empty")
    os.makedirs(path, exist_ok=True)
    with open(os.path.join(path, PROFILE_MARKER), "x", encoding="utf-8") as handle:
        json.dump({"schema": "agent-relay-test-profile-v1", "purpose": "disposable test account only"},
                  handle)
    return path


def _refuse_daily_profile(path):
    norm = path.replace("\\", "/").lower()
    if any(m in norm for m in DAILY_PROFILE_MARKERS):
        raise DevToolsUnavailable("profile_is_daily_browser_location")


def check_dedicated_profile(path):
    """A dedicated profile must be absolute, marked by create_dedicated_profile,
    and outside every known real-profile location."""
    if not isinstance(path, str) or not os.path.isabs(path):
        raise DevToolsUnavailable("profile_not_absolute")
    _refuse_daily_profile(os.path.abspath(path))
    marker = os.path.join(path, PROFILE_MARKER)
    try:
        with open(marker, "r", encoding="utf-8") as handle:
            if json.load(handle).get("schema") != "agent-relay-test-profile-v1":
                raise DevToolsUnavailable("profile_not_dedicated")
    except (OSError, ValueError):
        raise DevToolsUnavailable("profile_not_dedicated") from None
    return os.path.abspath(path)


def build_flags(extra_flags=(), dedicated_profile=None, headless=True):
    """Validate extra flags and return the full argv flag tuple.

    Default: a temporary --isolated profile that is deleted afterwards. With
    ``dedicated_profile`` (a marked disposable directory) the same profile is
    reused between runs so a TEST account can stay signed in; it never reaches
    a daily profile. ``headless=False`` is only for that dedicated profile."""
    for flag in extra_flags:
        text = str(flag).lower()
        name = _flag_name(flag)
        if text in FORBIDDEN_FLAGS or name in FORBIDDEN_FLAGS:
            raise DevToolsUnavailable("forbidden_flag")
        if name not in ALLOWED_EXTRA_FLAGS:
            raise DevToolsUnavailable("unlisted_flag")
        if name == "--chromearg" and any(bad in text for bad in FORBIDDEN_CHROME_SWITCHES):
            raise DevToolsUnavailable("forbidden_chrome_switch")
        # A non-switch value is a URL Chrome would open at launch (Puppeteer
        # only adds about:blank when every arg is a switch). Diagnostics never
        # navigate, so a launch URL is refused too.
        if name == "--chromearg" and not str(flag).split("=", 1)[-1].startswith("--"):
            raise DevToolsUnavailable("chrome_arg_not_a_switch")
    flags = list(BASE_FLAGS)
    if dedicated_profile is not None:
        profile = check_dedicated_profile(dedicated_profile)
        flags = [f for f in flags if f != "--isolated"] + ["--userDataDir=" + profile]
    elif not headless:
        raise DevToolsUnavailable("headed_requires_dedicated_profile")
    if not headless:
        flags = [f for f in flags if f != "--headless"]
    flags += list(extra_flags)
    if "--isolated" not in flags and not any(f.startswith("--userDataDir=") for f in flags):
        raise DevToolsUnavailable("isolation_missing")
    return tuple(flags)


def connect_flags(profile):
    """The ONLY way --autoConnect / --userDataDir reach the MCP server: built here, for a profile
    that devtools_browser.verify() has just confirmed. extra_flags can never carry them."""
    return ("--autoConnect", "--userDataDir=" + profile, "--categoryExtensions",
            "--no-usage-statistics", "--no-performance-crux", "--redactNetworkHeaders")


class DevToolsSession:
    """One MCP server process, observe-only."""

    def __init__(self, node, entry, extra_flags=(), client_factory=None,
                 timeout=30, max_restarts=2, backoff=(1.0, 2.0),
                 sleep=time.sleep, dedicated_profile=None, headless=True,
                 browser_profile=None, browser_verify=None, browser_quick_check=None):
        self._browser_profile, self._browser_verify, self._lease = None, None, None
        if browser_profile is not None:
            # Connect mode (W9 option A): attach to the controlled test browser started by
            # devtools_browser; MCP never owns its lifetime.
            if extra_flags or dedicated_profile is not None:
                raise DevToolsUnavailable("connect_mode_takes_no_other_flags")
            import devtools_browser
            self._browser_verify = browser_verify or devtools_browser.verify
            self._browser_quick_check = browser_quick_check or devtools_browser.quick_check
            lease = self._verified_lease(browser_profile)
            self._browser_profile = lease["profile"]
            self.flags = connect_flags(self._browser_profile)
        else:
            self.flags = build_flags(extra_flags, dedicated_profile, headless)
        # With a dedicated profile the MCP-launched Chrome IS the relay browser (W3-W14). Ending
        # the MCP process closes that Chrome (measured: 1 -> 0 browsers within 5 s), so a merely
        # slow/hung server is never terminated by this session; only close() ends it.
        self.owns_relay_browser = dedicated_profile is not None and browser_profile is None
        self.connect_mode = browser_profile is not None
        self._node, self._entry, self._timeout = node, entry, timeout
        self._factory = client_factory or self._default_factory
        self._max_restarts = max_restarts
        self._backoff = tuple(backoff)
        self._sleep = sleep
        self._client = None
        self._lock = threading.RLock()
        self.state = "stopped"
        self.restarts = 0
        self.spawns = 0
        self.tools = frozenset()
        self.last_reason = None
        # Set by devtools_diagnostics.observe_service_worker once this browser
        # listed the extension worker; a new server/browser starts unknown.
        self.worker_seen = False

    def _default_factory(self):
        return StdioClient(self._node, self._entry, self._timeout, self.flags)

    def _verified_lease(self, profile):
        try:
            return self._browser_verify(profile)
        except DevToolsUnavailable as error:
            raise DevToolsUnavailable("browser_identity_unverified:" + error.reason) from None

    def browser_identity(self):
        """Connect mode only: the verified lease (raises if the browser can no longer be confirmed)."""
        if not self.connect_mode:
            raise DevToolsUnavailable("not_connect_mode")
        return self._verified_lease(self._browser_profile)

    # -- lifecycle -------------------------------------------------------
    def _spawn(self):
        client = None
        if self.connect_mode:
            # Every (re)connect re-proves the target is still THIS test browser.
            self._lease = self._verified_lease(self._browser_profile)
        try:
            client = self._factory()
            negotiate(client)
            self.tools = frozenset(discover_tools(client))
        except ProbeError as error:
            self._discard(client)
            raise DevToolsUnavailable(str(error)) from None
        except Exception:
            self._discard(client)
            raise DevToolsUnavailable("startup_or_transport_failure") from None
        self._client = client
        self.spawns += 1  # MCP server processes started by this session (evidence of a restart)
        self.state = "ready"
        self.last_reason = None
        self.worker_seen = False

    @staticmethod
    def _discard(client):
        if client is not None:
            try:
                client.close()
            except Exception:
                pass

    def start(self):
        with self._lock:
            if self.state == "unavailable":
                raise DevToolsUnavailable("circuit_open")
            if self._client is not None:
                return self.capabilities()
            try:
                self._spawn()
            except DevToolsUnavailable as error:
                self.state, self.last_reason = "degraded", error.reason
                raise
            return self.capabilities()

    def _reconnect(self):
        """Bounded restart. Opens the circuit after max_restarts failures."""
        while self.restarts < self._max_restarts:
            delay = self._backoff[min(self.restarts, len(self._backoff) - 1)] \
                if self._backoff else 0
            self.restarts += 1
            self._sleep(delay)
            try:
                self._spawn()
                return
            except DevToolsUnavailable as error:
                self.last_reason = error.reason
        self.state = "unavailable"
        raise DevToolsUnavailable("circuit_open")

    def reset(self):
        """Operator action: close the circuit and allow a fresh start."""
        with self._lock:
            self.close()
            self.restarts = 0
            self.state = "stopped"
            self.last_reason = None

    def close(self):
        with self._lock:
            client, self._client = self._client, None
            if self.state != "unavailable":
                self.state = "stopped"
            self._discard(client)

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    # -- capability detection -------------------------------------------
    def capabilities(self):
        tools = self.tools
        return {
            "state": self.state,
            "tool_count": len(tools),
            "observe_tools_present": sorted(OBSERVE_TOOLS & tools),
            "observe_tools_missing": sorted(OBSERVE_TOOLS - tools),
            "extensions": "list_extensions" in tools,
            "console": "list_console_messages" in tools,
            "network": "list_network_requests" in tools,
            "fixed_script": SCRIPT_TOOL in tools,
            "mutating_tools_exposed_by_server": any(
                t in tools for t in ("click", "fill", "type_text", "press_key",
                                     "navigate_page", "install_extension")),
            "mutating_tools_callable": False,
        }

    # -- calls -----------------------------------------------------------
    def _call(self, name, arguments):
        with self._lock:
            if self.state == "unavailable":
                raise DevToolsUnavailable("circuit_open")
            if self._client is not None and self.connect_mode and \
                    not self._browser_quick_check(self._browser_profile, self._lease):
                # The browser was restarted (new lease or port file): this MCP may already be
                # attached to it unverified. Drop it; the respawn below re-runs the full verify.
                self._discard(self._client)
                self._client = None
            if self._client is None or not self._alive():
                self._discard(self._client)  # reap a dead process and its pipes
                self._client = None
                if self.state != "stopped" or self.restarts:
                    self._reconnect()
                else:
                    try:
                        self._spawn()
                    except DevToolsUnavailable as error:
                        self.state, self.last_reason = "degraded", error.reason
                        raise
            if name not in self.tools:
                raise DevToolsUnavailable("tool_not_offered")
            try:
                result = self._client.request(
                    "tools/call", {"name": name, "arguments": arguments})
            except ProbeError as error:
                if str(error) == "timeout" and self.owns_relay_browser and self._alive():
                    # Diagnostics unavailable, relay browser kept: retry on the same process later.
                    self.state, self.last_reason = "degraded", "timeout"
                    raise DevToolsUnavailable("timeout") from None
                self._mark_failed(str(error))
                raise DevToolsUnavailable(str(error)) from None
            except Exception:
                self._mark_failed("transport_failure")
                raise DevToolsUnavailable("transport_failure") from None
            self.restarts = 0  # a completed round trip refills the budget
            self.state, self.last_reason = "ready", None
            if result.get("isError"):
                # A tool-level error (e.g. service worker asleep) is a valid
                # observation, not a transport failure. Keep the session.
                return {"is_error": True, "text": _text_of(result)}
            return {"is_error": False, "text": _text_of(result)}

    def _alive(self):
        alive = getattr(self._client, "alive", None)
        return True if alive is None else bool(alive())

    def _mark_failed(self, reason):
        self.state, self.last_reason = "degraded", reason
        self._discard(self._client)
        self._client = None

    def call(self, name, arguments=None):
        """Call an allowlisted read-only tool. Returns {is_error, text}."""
        if name not in OBSERVE_TOOLS:
            raise DevToolsUnavailable("tool_not_allowed")
        return self._call(name, dict(arguments or {}))

    def call_fixed_script(self, script, page_id=None, service_worker_id=None):
        """Run one of the module-owned constant scripts. ``script`` must be
        an object from devtools_diagnostics.FIXED_SCRIPTS values."""
        from devtools_diagnostics import FIXED_SCRIPTS
        if script not in FIXED_SCRIPTS.values():
            raise DevToolsUnavailable("script_not_allowed")
        arguments = {"function": script}
        if service_worker_id:
            arguments["serviceWorkerId"] = service_worker_id
        elif page_id is not None:
            arguments["pageId"] = page_id
            arguments["waitForStableDom"] = False
        else:
            raise DevToolsUnavailable("script_target_missing")
        return self._call(SCRIPT_TOOL, arguments)


def _text_of(result):
    content = result.get("content")
    if not isinstance(content, list):
        return ""
    return "\n".join(c.get("text", "") for c in content
                     if isinstance(c, dict) and c.get("type") == "text")
