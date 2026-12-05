"""Agent Registry: any number of agents, any platform in platforms.py, several agents per
platform (e.g. two ChatGPT chats). Stored in relay_data/agents.json."""
import json
import os
import secrets
import threading

FIELDS = ("name", "platform", "url", "role")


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
            raise ValueError("unknown platform")
        if not url.startswith("https://") and not self.allow_http:
            raise ValueError("the chat URL must start with https://")
        host = (url.split("/")[2] if url.count("/") >= 2 else "").split(":")[0]
        hosts = self.platforms[platform].get("hosts", [])
        if not any(host == h or host.endswith("." + h) for h in hosts):
            raise ValueError("the URL is not on %s" % ", ".join(hosts))
        with self._lock:
            aid = data.get("id") or "agent-" + secrets.token_hex(3)
            if any(a["url"] == url and k != aid for k, a in self._agents.items()):
                raise ValueError("this chat is already bound to another agent")
            agent = dict(self._agents.get(aid, {}), id=aid)
            for f in FIELDS:
                if f in data:
                    agent[f] = str(data[f]).strip()
            agent["url"] = url
            agent.setdefault("name", self.platforms[platform]["name"])
            agent.setdefault("role", "")
            self._agents[aid] = agent
            self._save()
            return agent

    def delete(self, aid):
        with self._lock:
            self._agents.pop(aid, None)
            self._save()
