"""Agent Registry: any number of agents, any platform in platforms.py, several agents per
platform (e.g. two ChatGPT chats). Stored in relay_data/agents.json."""
import json
import os
import secrets
import threading

FIELDS = ("name", "platform", "url", "role")


class UserError(ValueError):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


class Registry:
    def __init__(self, data_dir, platforms, allow_http=False):
        self.allow_http = allow_http
        self.path = os.path.join(data_dir, "agents.json")
        self.platforms = platforms
        self._lock = threading.Lock()
        self._agents = {}
        if os.path.isfile(self.path):
            with open(self.path, encoding="utf-8") as f:
                self._agents = json.load(f)

    def _save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._agents, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def all(self):
        with self._lock:
            return {k: dict(v) for k, v in self._agents.items()}

    def upsert(self, data):
        url = (data.get("url") or "").strip()
        platform = data.get("platform")
        if platform not in self.platforms:
            raise UserError("unknown_platform", "unknown platform")
        if not url.startswith("https://") and not self.allow_http:
            raise UserError("need_https", "the chat URL must start with https://")
        host = (url.split("/")[2] if url.count("/") >= 2 else "").split(":")[0]
        hosts = self.platforms[platform].get("hosts", [])
        if not any(host == h or host.endswith("." + h) for h in hosts):
            raise UserError("wrong_host", "the URL is not on %s" % ", ".join(hosts))
        with self._lock:
            aid = data.get("id") or "agent-" + secrets.token_hex(3)
            from .platforms import classify
            page_kind = classify(self.platforms[platform], url)
            if page_kind is None:
                raise UserError("unsupported_chat_page", "the URL is not a recognized chat")
            new_chat = page_kind == "new"   # several new chats may share "/"
            if not new_chat and any(a["url"] == url and k != aid for k, a in self._agents.items()):
                raise UserError("url_taken", "this chat is already bound to another agent")
            agent = dict(self._agents.get(aid, {}), id=aid)
            for f in FIELDS:
                if f in data:
                    agent[f] = str(data[f]).strip()
            agent["url"] = url
            agent.setdefault("name", self.platforms[platform]["name"])
            if not agent["name"]:
                agent["name"] = self.platforms[platform]["name"]
            if any(a["name"].strip().lower() == agent["name"].lower() for k, a in self._agents.items() if k != aid):
                raise UserError("name_taken", "another agent already has this name")
            agent.setdefault("role", "")
            self._agents[aid] = agent
            self._save()
            return agent

    def rebind(self, aid, url):
        """A verified new-chat -> conversation URL change of the same tab (browser.page_id)."""
        with self._lock:
            if aid in self._agents and not any(a["url"] == url for k, a in self._agents.items() if k != aid):
                self._agents[aid]["url"] = url
                self._save()

    def delete(self, aid):
        with self._lock:
            self._agents.pop(aid, None)
            self._save()
