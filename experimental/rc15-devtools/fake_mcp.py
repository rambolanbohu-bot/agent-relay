"""Simulated MCP transport for unit tests. NOT real Chrome evidence.

Response texts copy the layout measured from chrome-devtools-mcp 1.15.0 in
cloud Linux headless Chrome (see README, "Measured upstream behaviour").
"""
from devtools_probe import ProbeError

EXT_ID = "jeelmedmciafjnfdpnjgbgipplcddhka"
TOOLS = ["list_pages", "list_extensions", "list_console_messages",
         "list_network_requests", "evaluate_script", "click", "navigate_page",
         "install_extension", "fill", "type_text", "press_key"]

PAGES = ("## Pages\n1: about:blank\n2: https://chatgpt.com/c/PRIVATE-CONVERSATION-ID [selected]\n"
         "## Extension Service Workers\nsw-1: chrome-extension://" + EXT_ID + "/background.js")
EXTENSIONS = '## Extensions\nid=' + EXT_ID + ' "Agent Relay Browser Adapter" v1.0.2 Enabled'
SW_CONSOLE = ("## Console messages\nShowing 1-3 of 3 (Page 1 of 1).\n"
              "msgid=1 [log] [agent-relay-adapter] native host connected (1 args)\n"
              "msgid=2 [log] [agent-relay-adapter] native host disconnected: "
              "Specified native messaging host not found. (1 args)\n"
              "msgid=3 [log] [agent-relay-adapter] reconnect attempt 1 in 1000ms (host disconnected) (1 args)")
PAGE_CONSOLE = ("## Console messages\nShowing 1-2 of 2 (Page 1 of 1).\n"
                "msgid=1 [error] Bearer abcdefghijklmnop leaked in page text "
                "for alice@example.com (0 args)\n"
                "msgid=2 [issue] Page layout may be unexpected (count: 1)")
NETWORK = ("## Network requests\nShowing 1-3 of 3 (Page 1 of 3).\n"
           "reqid=1 GET https://chatgpt.com/backend-api/conversation/PRIVATE?token=abc123secret [200]\n"
           "reqid=2 POST https://chatgpt.com/backend-api/f/conversation [429]\n"
           "reqid=3 GET https://cdn.example.org/a.js [failed]")
def dom_text(**over):
    state = {"composer_count": 1, "send_present": True, "send_disabled": False,
             "stop_present": False, "assistant_nodes": 2, "user_nodes": 2,
             "composer_primary": True, "send_primary": True, "assistant_primary": True,
             "composer_rich": False, "page_hidden": False, "page_focused": True}
    state.update(over)
    import json
    return "Script ran on page and returned:\n```json\n" + json.dumps(state) + "\n```"


def reply_text(nodes=2, length=120, fingerprint=12345, stop=False):
    import json
    return ("Script ran on page and returned:\n```json\n" + json.dumps(
        {"assistant_nodes": nodes, "last_len": length, "last_hash": fingerprint,
         "stop_present": stop}) + "\n```")


DOM = dom_text()
LINK_STATE = ('Script ran on page and returned:\n```json\n'
              '{"storage_available":true,"link_recorded":true,"circuit_open":false,'
              '"reconnects":1,"confirmed_drops":0}\n```')
SW_STATE = ('Script ran on page and returned:\n```json\n'
            '{"runtime_id_present":true,"native_api":true}\n```')


def text(body, error=False):
    return {"content": [{"type": "text", "text": body}], "isError": error}


class FakeClient:
    """Scriptable client. ``fail_after`` makes the transport die after N calls."""

    def __init__(self, tools=TOOLS, responses=None, protocol="2025-03-26",
                 fail_after=None, init_error=None):
        self.tools, self.protocol = list(tools), protocol
        self.responses = dict(responses or {})
        self.calls, self.closed = [], False
        self.fail_after, self.init_error = fail_after, init_error
        self.tool_calls = 0
        self._alive = True

    def alive(self):
        return self._alive and not self.closed

    def close(self):
        self.closed = True

    def default(self, name, arguments):
        if name == "list_pages":
            return text(PAGES)
        if name == "list_extensions":
            return text(EXTENSIONS)
        if name == "list_console_messages":
            return text(SW_CONSOLE if "serviceWorkerId" in arguments else PAGE_CONSOLE)
        if name == "list_network_requests":
            return text(NETWORK)
        if name == "evaluate_script":
            if "serviceWorkerId" in arguments:
                return text(LINK_STATE if "agentRelayHostLink" in arguments["function"] else SW_STATE)
            return text(reply_text() if "last_hash" in arguments["function"] else DOM)
        return text("ok")

    def request(self, method, params=None, notify=False):
        self.calls.append((method, params))
        if self.init_error and method == "initialize":
            raise ProbeError(self.init_error)
        if method == "initialize":
            return {"protocolVersion": self.protocol}
        if method == "notifications/initialized":
            return None
        if method == "tools/list":
            return {"tools": [{"name": n} for n in self.tools]}
        if method == "tools/call":
            self.tool_calls += 1
            if self.fail_after is not None and self.tool_calls > self.fail_after:
                self._alive = False
                raise ProbeError("transport_closed")
            name, arguments = params["name"], params["arguments"]
            handler = self.responses.get(name)
            if handler is None:
                return self.default(name, arguments)
            return handler(arguments) if callable(handler) else handler
        raise AssertionError(method)
