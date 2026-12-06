"""Agent Relay V2: real-time two-AI meetings (group chat with a host AI and the human).

Replaces only the fixed-round scheduler of engine.py. Reused unchanged: the Candidate 8
Adapter (send transaction, reply binding, one consumption per final reply, project-wide
recovery gate), file_log (append-only ledger, dedup, effective transcript, recovery
validation) and locking; browser.py is the transport.

How a meeting runs (one router thread for the one running meeting):
- every message (human, AI reply, Relay notice) gets a meeting number (#no) and is
  forwarded as its ORIGINAL text with its real sender to the members it is for;
- each agent has its own queue and state: idle -> sending -> generating -> idle, or
  error / uncertain. Messages for an agent that is sending or generating wait in its queue;
  when it is idle, everything queued for it goes out in ONE delivery, one header per message;
- a delivery is "delivered" only after the page shows it as the chat's last user message.
  An unknown outcome freezes only that agent's queue until the human answers; nothing is
  ever re-sent automatically. A definite "not sent" goes back to the queue;
- no rounds and no full history: an AI receives only what is new for it (plus an intro the
  first time it hears from this meeting);
- the host's first-line commands (/summary, /artifact, /final) are the only commands; Relay
  validates them, and they only save outcomes or end the meeting;
- budgets (message length by prompt, number of AI messages, minutes, AI-to-AI chain) stop
  normal exchange; the human's messages and the host's summaries still go through.
"""
import hashlib
import json
import os
import re
import secrets
import threading
import time

from . import engine as E
from . import storage
from .engine import UserError, detect_lang, parse_mentions

file_log, FileLock = E.file_log, E.FileLock
# V2 keeps every original in full (final plans are often longer than the Candidate 8 default
# of 8000 chars). The core source is unchanged; only this process raises the cap.
file_log.MAX_CONTENT_CHARS = max(file_log.MAX_CONTENT_CHARS, 200000)

USER, RELAY = "user", "relay"
MODES = ("free", "brainstorm", "debate", "review", "custom")
ARTIFACT_KINDS = ("final", "summary", "plan", "tasks", "checklist", "review")
MAX_MEMBERS = 2
DEFAULT_BUDGET = {"chars": 500, "max_ai": 20, "minutes": 15, "chain": 10}
LONG_FACTOR = 1.5
CONTEXT_ITEMS = 10                     # originals a replacement member receives
CMD_RE = re.compile(r"^[\s>*_`#]*/(final|summary|artifact|topic|close)\b[ \t:：]*([^\n]*)", re.I)
MAX_FILE_BYTES = 20 * 1024 * 1024          # application limit; the platform's own limit applies if stricter

T = {
    "zh": {
        "host": "主持人", "member": "成员", "user": "用户", "relay": "Agent Relay",
        "intro": "【Agent Relay 会议】你正在参加一场实时会议，由 Agent Relay 转发每位参会者的原话。\n"
                 "【会议目标】{goal}\n【参会者】{people}、用户（人类，最高权限）\n【你的身份】{me}\n"
                 "【会议模式】{mode}\n【规则】转发的每条消息格式为【#编号 发送者（身份）· 时间】+ 原文。请直接回应其他参会者，"
                 "不要复述他们的原文；每次发言控制在约 {chars} 字以内；只有主持人能结束会议。",
        "host_cmds": "【主持人指令】需要时把指令写在回复的第一行（只有主持人的指令有效，Agent Relay 只据此保存成果或结束会议）：\n"
                     "/summary —— 阶段总结（共识、分歧、下一步）\n/artifact plan|tasks|checklist|review 标题 —— 保存成果"
                     "（方案 / 开发任务书 / 验收清单 / 审核报告）\n/topic 议题 —— 开启新议题（上一个议题随之关闭）\n"
                     "/close —— 关闭当前议题\n/final —— 最终可执行方案，会议随即结束",
        "modes": {"free": "自由讨论：围绕目标自由交流，互相补充和纠错；主持人推进到可执行的方案。",
                  "brainstorm": "头脑风暴：先尽量多地提出不同想法，暂不否定；主持人适时归纳、筛选。",
                  "debate": "正反辩论：主持人指定正反方，双方用论据和证据质疑对方；主持人最后裁决。",
                  "review": "独立审核：一方提出方案，另一方作为独立审核者找出错误、风险和遗漏并给出结论。",
                  "custom": "自定义会议：{rules}"},
        "head": "【#{no} {who} · {hm}】", "footer": "—— 你是 {me}。请直接回应，约 {chars} 字以内。",
        "footer_free": "—— 你是 {me}。", "sys": "Agent Relay · 系统",
        "open": "会议开始。请作为主持人开场：拆解目标、说明分工，然后给出你的第一个观点。",
        "req_final": "用户请求结束：请主持人在回复第一行写 /final，然后给出最终可执行方案（不受字数限制），包括：目标、方案、"
                     "分工与步骤、风险及应对、验收标准、尚未解决的分歧。",
        "req_summary": "用户请求阶段总结：请主持人在回复第一行写 /summary，然后总结已达成的共识、分歧和下一步。",
        "host_changed": "主持人改为 {who}。", "you_host": "你现在是本次会议的主持人。",
        "goal_changed": "用户修改了会议目标：{goal}", "reopened": "用户重新开启了会议。",
        "joined": "{who} 替换 {old} 加入会议。", "context": "会议记录：以下是最近 {n} 条原文（共 {total} 条）。",
        "rebuilt": "注意：原来的聊天无法打开，这是在新聊天中重建的会议上下文。",
        "long": "提示：#{no} {who} 的发言约 {n} 字，超过约定的 {chars} 字，请主持人提醒控制篇幅。",
        "none": "（尚未设定）", "extra_rules": "【补充规则】{rules}",
        "file_ok": "【附件】{name}（已随本消息上传）", "file_bad": "【附件】{name} 未能上传（{why}），本消息未附带该文件。",
        "file_unsupported": "【附件】{name}：该平台不支持此文件类型，未上传。",
        "file_skipped": "【附件】{name}：未能上传给你，用户选择不附带该文件继续。",
    },
    "en": {
        "host": "host", "member": "member", "user": "User", "relay": "Agent Relay",
        "intro": "[Agent Relay meeting] You are in a real-time meeting; Agent Relay forwards each participant's own words.\n"
                 "[Goal] {goal}\n[Participants] {people}, User (human, final authority)\n[You are] {me}\n"
                 "[Mode] {mode}\n[Rules] Every forwarded message is \"[#number sender (role) · time]\" + the original text. "
                 "Answer the others directly, do not repeat their text; keep each message to about {chars} characters; "
                 "only the host can end the meeting.",
        "host_cmds": "[Host commands] When needed, put one on the FIRST line of your reply (only the host's commands count; "
                     "Agent Relay only saves outcomes or ends the meeting with them):\n/summary - stage summary (agreed, "
                     "disagreements, next steps)\n/artifact plan|tasks|checklist|review Title - save an outcome (plan / "
                     "development task list / acceptance checklist / review report)\n/final - the final executable plan; "
                     "the meeting ends\n/topic Title - open a new topic (closes the current one)\n/close - close the "
                     "current topic",
        "modes": {"free": "Free discussion: talk freely toward the goal, add to and correct each other; the host drives "
                          "to an executable plan.",
                  "brainstorm": "Brainstorm: first produce as many different ideas as possible without rejecting any; "
                                "the host groups and selects them.",
                  "debate": "Debate: the host assigns for and against; both sides challenge each other with arguments "
                            "and evidence; the host decides.",
                  "review": "Independent review: one side proposes, the other reviews independently for errors, risks "
                            "and gaps and gives a verdict.",
                  "custom": "Custom meeting: {rules}"},
        "head": "[#{no} {who} · {hm}]", "footer": "-- You are {me}. Reply directly, about {chars} characters at most.",
        "footer_free": "-- You are {me}.", "sys": "Agent Relay · system",
        "open": "The meeting starts. As the host, open it: break down the goal, assign duties, then give your first view.",
        "req_final": "The user asks to finish: host, put /final on the first line, then give the final executable plan "
                     "(no length limit): goal, solution, duties and steps, risks and mitigations, acceptance criteria, "
                     "open disagreements.",
        "req_summary": "The user asks for a stage summary: host, put /summary on the first line, then summarise what is "
                       "agreed, the disagreements and the next steps.",
        "host_changed": "The host is now {who}.", "you_host": "You are now the host of this meeting.",
        "goal_changed": "The user changed the goal: {goal}", "reopened": "The user reopened the meeting.",
        "joined": "{who} joins, replacing {old}.", "context": "Meeting record: the last {n} original messages (of {total}).",
        "rebuilt": "Note: the earlier chat could not be opened; this is the meeting context rebuilt in a new chat.",
        "long": "Note: #{no} by {who} has about {n} characters, more than the agreed {chars}; host, please ask to keep "
                "messages short.",
        "none": "(not set)", "extra_rules": "[Extra rules] {rules}",
        "file_ok": "[Attachment] {name} (uploaded with this message)",
        "file_bad": "[Attachment] {name} could not be uploaded ({why}); this message does not include it.",
        "file_unsupported": "[Attachment] {name}: this platform does not accept this file type; not uploaded.",
        "file_skipped": "[Attachment] {name} could not be uploaded to you; the user chose to continue without it.",
    },
}


def _now():
    return time.time()


def parse_command(text):
    """(command, argument line, body) when the FIRST non-empty line is a host command."""
    for line in (text or "").splitlines():
        if line.strip():
            m = CMD_RE.match(line)
            if not m:
                return None
            body = (text or "").split(line, 1)[1].strip()
            return m.group(1).lower(), m.group(2).strip(), body or (text or "").strip()
    return None


class Meetings:
    session_wait_s = 20
    auto_verify_s, verify_every_s = 300, 3
    not_sent_hold_s, not_sent_checks = 60, 5
    busy_retry_max = 40
    submitted_no_turn_s = 60
    attach_checks_max, attach_check_every_s = 4, 8
    def __init__(self, data_dir, registry, platforms, poll_s=1.0, reply_timeout_s=900):
        self.data_dir, self.registry, self.platforms = data_dir, registry, platforms
        self.poll_s, self.reply_timeout_s = poll_s, reply_timeout_s
        self.adapter = E.Adapter(data_dir, mode="native_host")
        self.log_path = self.adapter.log_path
        os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
        self.mdir = os.path.join(data_dir, "meetings")
        os.makedirs(self.mdir, exist_ok=True)
        self.browser, self.active, self.storage_error = None, None, None
        self.error_log = []
        self._lock = threading.RLock()
        self._thread, self._gen = None, 0
        self.set_browser(None)
        for m in self.list():
            self._after_restart(m["id"])

    # -- transport -------------------------------------------------------------------
    def set_browser(self, browser):
        """browser: browser.Browser (or a test double) with write / wait / open_page / unpin /
        connected; None when Chrome is not connected."""
        self.browser = browser
        self.adapter.native_host_connected = lambda: self.browser is not None and self.browser.connected()
        if browser is not None:
            self.adapter._write_command = browser.write
            self.adapter._wait_outbox = browser.wait

    def connected(self):
        return self.browser is not None and self.browser.connected()

    def agent_views(self):
        """The registry's agents, with the URLs of the running meeting's chats (browser.agents)."""
        out = self.registry.all()
        if self.active:
            try:
                m = self.get(self.active)
            except (OSError, ValueError, UserError):
                return out
            for aid, url in m.get("bindings", {}).items():
                if aid in out and url:
                    out[aid] = dict(out[aid], url=url)
        return out

    def rebind(self, aid, url):
        """browser.page_id verified a new-chat -> conversation URL change in the pinned tab."""
        if self.active:
            self._mutate(self.active, lambda m: m["bindings"].__setitem__(aid, url) if aid in m["bindings"] else None)

    # -- persistence -----------------------------------------------------------------
    def _path(self, mid):
        if not re.match(r"^M-[\w-]+$", mid or ""):
            raise UserError("not_found", "meeting not found")
        return os.path.join(self.mdir, mid + ".json")

    def get(self, mid):
        try:     # under the lock: Windows cannot replace a file another thread has open
            with self._lock:
                return storage.read_json(self._path(mid))
        except FileNotFoundError:
            raise UserError("not_found", "meeting not found") from None

    def _save(self, m):
        """Unique temporary file + bounded retry of the rename (storage.py). On a final failure
        the previous state file is intact and StorageError is raised; the ledger (written
        first for every message) lets _reconcile repair the state later."""
        m["updated"] = _now()
        storage.write_json(self._path(m["id"]), m)

    def _mutate(self, mid, fn):
        with self._lock:
            m = self.get(mid)
            out = fn(m)
            self._save(m)
            return out

    def list(self):
        out = []
        for n in os.listdir(self.mdir):
            if n.endswith(".json"):
                try:
                    out.append(self.get(n[:-5]))
                except (OSError, ValueError, UserError):
                    pass
        return sorted(out, key=lambda m: m.get("updated", 0), reverse=True)

    def _project_lock(self, mid):
        return FileLock(self.log_path + ".project-%s.lock" % E._sha(mid)[:16], timeout=30)

    # -- helpers ---------------------------------------------------------------------
    @staticmethod
    def _L(m):
        return T[m["lang"]]

    def _who(self, m, aid):
        L = self._L(m)
        if aid == USER:
            return L["user"]
        if aid == RELAY:
            return L["sys"]
        p = m["people"].get(aid, {})
        role = L["host"] if aid == m["host"] else L["member"]
        if p.get("duty"):
            role += " · " + p["duty"]
        return ("%s（%s）" if m["lang"] == "zh" else "%s (%s)") % (p.get("name", aid), role)

    def _event(self, m, text, show=False, **extra):
        m.setdefault("events", []).append(dict(extra, t=_now(), text=text, show=show))
        m["events"] = m["events"][-500:]

    def _elapsed_min(self, m):
        return (m.get("run_s", 0) + ((_now() - m["run_since"]) if m.get("run_since") else 0)) / 60.0

    def _set_status(self, m, status, note=None, reason=None):
        if m["status"] == "running" and status != "running" and m.get("run_since"):
            m["run_s"] = m.get("run_s", 0) + _now() - m["run_since"]
            m["run_since"] = None
        if status == "running" and not m.get("run_since"):
            m["run_since"] = _now()
        if m["status"] != status:
            m["status"] = status
            self._event(m, note or status, show=True, status=status)
        if status == "paused":                               # AR-FIX-001: who / what paused it
            m["pause_reason"] = reason or {"kind": "user" if note == "paused by the user" else
                                           "disconnected" if note == "paused: browser disconnected" else
                                           "restart" if note == "paused: Agent Relay restarted" else
                                           "other_meeting" if note == "paused: another meeting started" else "other",
                                           "t": _now()}
        elif status in ("running", "budget"):
            m.pop("pause_reason", None)

    def _agent(self, m, aid):
        return m["agents"].setdefault(aid, {"state": "idle", "issue": None, "detail": None, "since": _now(),
                                            "inflight": None, "retries": 0, "next_try": 0})

    def _ledger_max_no(self, mid, records=None):
        records = records if records is not None else file_log.read_records(self.log_path)
        return max([r["no"] for r in records if r.get("project_id") == mid and isinstance(r.get("no"), int)] or [0])

    def _ledger_max_seq(self):
        recs = file_log.read_records(self.log_path)
        return recs[-1]["seq"] if recs else 0

    def _reserve_no(self, mid, records=None):
        """The next meeting number: above both the state's counter and every number already
        in the ledger (a lost state save can never make two messages share a number)."""
        return max(self.get(mid)["next_no"], self._ledger_max_no(mid, records) + 1)

    def _add_item(self, m, frm, kind, text, recipients, label=None, priority=False, no=None):
        """A numbered public message, queued for `recipients`. The ledger record (the
        authoritative copy) is written by the caller, before this state change."""
        no = no if no is not None else m["next_no"]
        if str(no) in m["items"]:
            raise UserError("number_taken", "meeting number %s already used" % no)
        m["next_no"] = max(m["next_no"], no) + 1
        m["items"][str(no)] = {"no": no, "from": frm, "kind": kind, "t": _now(), "text": text, "label": label,
                               "priority": priority, "to": {}, "sent_at": {}}
        for aid in recipients:
            self._queue(m, aid, no)
        return no

    def _queue(self, m, aid, no):
        m["items"][str(no)]["to"][aid] = "queued"
        m["queues"].setdefault(aid, []).append(no)

    def _record(self, rec):
        return file_log.append_record(self.log_path, rec)

    # -- create / list ---------------------------------------------------------------
    def create(self, goal, members, host=None, mode="free", rules="", title="", duties=None, budget=None,
               lang="auto"):
        known = self.registry.all()
        goal = (goal or "").strip()
        if not goal:
            raise UserError("need_goal", "enter the meeting goal")
        if mode not in MODES:
            raise UserError("bad_mode", "unknown mode")
        if len(members) != MAX_MEMBERS or len(set(members)) != len(members) or any(a not in known for a in members):
            raise UserError("need_two_agents", "choose two different AI members")
        if any(a in ("chatgpt", "muse") for a in members):
            raise UserError("bad_agent_id", "agent ids 'chatgpt' / 'muse' are reserved by the Candidate 8 adapter")
        if len({known[a]["name"].strip().lower() for a in members}) != len(members):
            raise UserError("duplicate_names", "give each member a different name")
        host = host if host in members else members[0]
        b = dict(DEFAULT_BUDGET)
        for k, v in (budget or {}).items():
            if k in b and v not in (None, ""):
                b[k] = max(1, min(int(v), 100000))
        mid = "M-" + time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)
        lang = lang if lang in T else detect_lang(goal)
        duties = duties or {}
        m = {"id": mid, "title": (title or "").strip() or goal.splitlines()[0][:60], "goal": goal, "mode": mode,
             "rules": (rules or "").strip(), "lang": lang, "created": _now(), "updated": _now(), "archived": False,
             "status": "ready", "host": host, "members": list(members), "former": {},
             "people": {a: {"name": known[a]["name"], "platform": known[a]["platform"],
                            "duty": (duties.get(a) or known[a].get("role") or "").strip()} for a in members},
             "budget": b, "ai_count": 0, "chain": 0, "run_s": 0, "run_since": None, "started": False,
             "bindings": {a: None for a in members}, "sessions": {a: {"intro": False, "state": "new"} for a in members},
             "agents": {}, "queues": {a: [] for a in members}, "items": {}, "next_no": 1, "long_notes": [],
             "artifacts": [], "warnings": {}, "events": []}
        for a in members:
            self._agent(m, a)
        self._event(m, "created")
        with self._lock:
            self._save(m)
        self._record({"kind": "project", "project_id": mid, "engine": "multi", "topic": m["title"][:200],
                      "status": "CREATED", "agents": list(members), "meeting": "v2",
                      "participants": {a: dict(m["people"][a]) for a in members}})
        self._record({"kind": "meeting_event", "project_id": mid, "event": "created", "content": goal,
                      "host": host, "mode": mode})
        return mid

    # -- sessions (fresh chat per meeting; restore when continuing) ----------------------
    def _sent_texts(self, mid, aid, since_seq=0):
        """(first, last, count) of the texts Agent Relay delivered to this agent in this meeting
        (effective ledger messages; after since_seq when its chat was rebuilt)."""
        recs = file_log.read_records(self.log_path)
        sent = [r for r in file_log.project_view(recs, mid)["effective"]
                if r.get("status") == "sent" and r.get("recipient") == aid and (r.get("seq") or 0) > since_seq]
        if not sent:
            return None, None, 0
        return sent[0]["content"], sent[-1]["content"], len(sent)

    def _resume_state(self, mid, aid):
        """After a session problem is solved: replying if its last delivery has no reply yet."""
        recs = file_log.read_records(self.log_path)
        eff = file_log.project_view(recs, mid)["effective"]
        last_sent = max([r["seq"] for r in eff if r.get("status") == "sent" and r.get("recipient") == aid] or [0])
        last_reply = max([r["seq"] for r in eff if r.get("status") == "received" and r.get("sender") == aid] or [0])
        return "generating" if last_sent > last_reply else "idle"

    def _ensure_sessions(self, mid, only=None):
        """Find each member's chat for this meeting.
        - Nothing delivered to it yet: a fresh chat is opened (or the one opened earlier in this
          connection is kept).
        - Something was delivered: ONLY a tab that is verified to be this meeting's chat is used
          (browser.identify: same site, first and last user messages are exactly the first and
          last texts Agent Relay delivered there). A blank page, another private chat or a
          lookalike is never bound and never reported as restored. One verified tab -> bound
          (and the saved URL follows it); several -> the user chooses; none -> the saved
          conversation URL is opened in the background and verified the same way; if that
          fails (or the saved URL is only a new-chat page) the agent is marked
          session_unavailable. Nothing already delivered is ever sent again."""
        b = self.browser
        if not hasattr(b, "open_page"):
            return
        from .platforms import classify, new_chat_url
        known = self.registry.all()
        m = self.get(mid)
        for aid in (only or m["members"]):
            if aid not in m["members"]:
                continue
            st = self._agent(m, aid)
            if st["state"] in ("sending", "uncertain"):
                continue                                     # the user resolves that first
            if st["state"] == "error" and st["issue"] in ("session_unavailable", "session_choose") and not only:
                continue
            url = m["bindings"].get(aid)
            cfg = self.platforms.get(known.get(aid, {}).get("platform"), {})
            first, last, n = self._sent_texts(mid, aid, m["sessions"].get(aid, {}).get("since_seq", 0))
            try:
                if n == 0:
                    pin = b.pins.get(aid) if hasattr(b, "pins") else None
                    if url and pin is not None and dict(b.pages()).get(pin) == url:
                        self._mutate(mid, lambda x: x["sessions"][aid].update(state="ok"))
                        self._composer_precheck(mid, aid)
                        continue
                    _, loaded = b.open_page(aid, new_chat_url(cfg, known[aid]["url"]))
                    kind = classify(cfg, loaded)
                    self._mutate(mid, lambda x: (x["bindings"].__setitem__(aid, loaded),
                                                 x["sessions"][aid].update(state="ok" if kind else "unknown")))
                    self._composer_precheck(mid, aid)
                    continue
                self._verify_session(mid, aid, url, cfg, first, last)
            except Exception as error:                      # the router reports a missing tab per agent
                self._mutate(mid, lambda x, e=str(error): self._event(x, "open_page_failed: " + e[:160], agent=aid))

    def _composer_precheck(self, mid, aid):
        """AR-FIX-002: before a meeting sends anything to this AI, its message box must be empty.
        Text Agent Relay itself left unsent (its hash is in the persisted draft list, any meeting)
        is copied to relay_data/drafts_saved and removed, then the box is read again. Anything else
        - text nobody can prove is Relay's (the user's draft), or attachments - is NOT touched: this
        AI is held ("composer_not_clean") until the user confirms the clean-up."""
        b = self.browser
        if not hasattr(b, "composer_snapshot"):
            return True
        snap = {}
        for _ in range(10):                                   # a new tab may still restore its draft
            try:
                snap = b.composer_snapshot(aid)
            except Exception:
                snap = {}
            if snap.get("ok"):
                break
            time.sleep(1)
        if not snap.get("ok"):
            return True                                       # the page check reports an unusable page
        own = {d["hash"] for d in getattr(b, "drafts", []) if d.get("agent") == aid}
        if snap["text_len"] and snap["loose_hash"] in own and not snap["attachments"]:
            self._save_draft_copy(mid, aid, "relay")
            left = b.composer_clear(aid, snap["loose_hash"])
            if left.get("ok") and not left.get("text_len"):
                self._mutate(mid, lambda x: self._event(x, "old_relay_draft_cleared", show=True, agent=aid))
                return True
            snap = dict(snap, text_len=left.get("text_len", snap["text_len"]))
        if snap["text_len"] or snap["attachments"]:
            def hold(x):
                st = self._agent(x, aid)
                st.update(state="error", issue="composer_not_clean",
                          detail="text" if snap["text_len"] and not snap["attachments"] else
                          "attachments" if not snap["text_len"] else "text_and_attachments")
                self._event(x, "composer_not_clean", show=True, agent=aid)
            self._mutate(mid, hold)
            return False
        return True

    def _save_draft_copy(self, mid, aid, who):
        try:
            snap = self.browser.composer_snapshot(aid, read_text=True)
            if snap.get("text"):
                folder = os.path.join(self.data_dir, "drafts_saved")
                os.makedirs(folder, exist_ok=True)
                with open(os.path.join(folder, "%s-%s-%s-%d.txt" % (mid, aid, who, int(_now()))), "w", encoding="utf-8") as f:
                    f.write(snap["text"])
        except Exception:
            pass

    def clear_composer(self, mid, aid):
        """The user confirmed: copy what is in this AI's message box to relay_data/drafts_saved, then
        empty it and remove its attachments; read it again. The conversation is not touched."""
        m = self.get(mid)
        if aid not in m["members"]:
            raise UserError("not_participant", "not a member")
        self._save_draft_copy(mid, aid, "user")
        snap = self.browser.composer_snapshot(aid)
        left = self.browser.composer_clear(aid, snap.get("loose_hash"), attachments=True)
        if not left.get("ok") or left.get("text_len") or left.get("attachments"):
            raise UserError("composer_not_cleared", "the message box could not be emptied; please empty it in the chat")

        def ok(x):
            st = self._agent(x, aid)
            if st.get("issue") == "composer_not_clean":
                st.update(state="idle", issue=None, detail=None)
            self._event(x, "composer_cleared_by_user", show=True, agent=aid)
        self._mutate(mid, ok)

    def _verify_session(self, mid, aid, url, cfg, first, last):
        from .platforms import classify
        b = self.browser
        pin = b.pins.get(aid)
        n = self._sent_texts(mid, aid, self.get(mid)["sessions"].get(aid, {}).get("since_seq", 0))[2]
        if pin is not None and b.identify(aid, pin, first, last, n)[0]:
            self._session_ok(mid, aid, dict(b.pages())[pin])
            return
        b.unpin(aid)
        cands = b.candidates(aid, first, last, n)
        good = [c for c in cands if c["ok"]]
        if len(good) == 1:
            self._session_ok(mid, aid, b.bind_verified(aid, good[0]["page"], first, last, n))
            return
        if len(good) > 1:
            self._session_problem(mid, aid, "session_choose", [{k: c[k] for k in ("page", "path")} for c in good])
            return
        if url and classify(cfg, url) == "chat":                # reopen the saved conversation, then verify
            pid, _ = b.open_page(aid, url)
            why = "empty_chat"
            for _ in range(self.session_wait_s):          # the saved chat may take a while to render
                ok, why = b.identify(aid, pid, first, last, n)
                if ok or why not in ("empty_chat", "first_message_differs", "last_message_differs"):
                    break
                time.sleep(1)
            if ok:
                self._session_ok(mid, aid, b.bind_verified(aid, pid, first, last, n))
                return
            b.unpin(aid)
            self._session_problem(mid, aid, "session_unavailable", [], why)
            return
        self._session_problem(mid, aid, "session_unavailable", [], "new_chat_url_only")

    def _session_ok(self, mid, aid, url):
        state = self._resume_state(mid, aid)

        def fn(x):
            old = x["bindings"].get(aid)
            x["bindings"][aid] = url
            x["sessions"][aid].update(state="verified", candidates=[], reason=None)
            st = self._agent(x, aid)
            if st["state"] == "error" and str(st.get("issue")).startswith("session_"):
                st.update(state=state, issue=None, detail=None, since=_now())
            if old != url:
                self._event(x, "session_verified", show=True, agent=aid)
        self._mutate(mid, fn)

    def _session_problem(self, mid, aid, issue, candidates, reason=None):
        def fn(x):
            x["sessions"][aid].update(state="unavailable" if issue == "session_unavailable" else "choose",
                                      candidates=candidates, reason=reason)
            st = self._agent(x, aid)
            if st["state"] in ("idle", "generating", "error"):
                st.update(state="error", issue=issue, detail=reason)
            self._event(x, issue, show=True, agent=aid)
        self._mutate(mid, fn)

    def bind_tab(self, mid, aid, page):
        """The user picked one of the verified tabs (session_choose). It is verified again."""
        m = self.get(mid)
        if aid not in m["members"]:
            raise UserError("not_participant", "not a member")
        first, last, n = self._sent_texts(mid, aid, m["sessions"].get(aid, {}).get("since_seq", 0))
        if not n:
            raise UserError("nothing_delivered", "nothing was delivered to this AI yet")
        from .browser import Refused
        try:
            url = self.browser.bind_verified(aid, int(page), first, last, n)
        except Refused as error:
            raise UserError("session_not_verified", str(error)) from None
        self._session_ok(mid, aid, url)
        if self.get(mid)["status"] in ("running", "budget"):
            self._start_thread(mid)

    def _page_check(self, mid):
        """Read (never change) each member's chat: is it a usable, signed-in chat page, and
        which model it shows (ChatGPT is expected to be Instant). An unusable page is shown as
        such before anything is sent."""
        b = self.browser
        if not hasattr(b, "probe"):
            return
        m = self.get(mid)
        warn = {}
        for aid in m["members"]:
            st0 = self._agent(m, aid)
            if st0["state"] != "idle" and not (st0["state"] == "error" and str(st0.get("issue")).startswith("page_")):
                continue
            cfg = self.platforms.get(m["people"][aid]["platform"], {})
            st = {}
            for i in range(20):                               # a new tab may still be loading
                try:
                    st = b.probe(aid)
                except Exception as error:
                    st = {"error": str(error)}
                if st.get("ok") and (st.get("model") or not cfg.get("preferred_model") or i >= 4):
                    break
                time.sleep(1)
            problem = "login" if st.get("login") else "unavailable" if st.get("unavailable") else \
                None if st.get("ok") else "not_ready"
            if problem:
                self._mutate(mid, lambda x, p=problem, d=st.get("unavailable") or st.get("error"): (
                    self._agent(x, aid).update(state="error", issue="page_" + p, detail=d),
                    self._event(x, "page_" + p, show=True, agent=aid)))
                continue
            if cfg.get("preferred_model"):
                model = st.get("model")
                ok = bool(model and re.search(cfg["preferred_model"], model, re.I))
                warn[aid] = {"model": model, "expected": cfg.get("preferred_model_label"), "ok": ok}
        self._mutate(mid, lambda x: x.__setitem__("warnings", warn))

    # -- lifecycle -------------------------------------------------------------------
    def start(self, mid):
        """Start or resume. Only one meeting runs at a time: another running one is paused."""
        m = self.get(mid)
        if m["status"] == "ended":
            raise UserError("ended", "the meeting has ended; reopen it first")
        if m["status"] == "blocked":
            raise UserError("recover_first", "click Recover first")
        if not self.connected():
            raise UserError("not_connected", "connect Chrome first")
        with self._lock:
            other = self.active if self.active and self.active != mid else None
        if other:
            self._mutate(other, lambda x: self._set_status(x, "paused", "paused: another meeting started")
                         if x["status"] in ("running", "budget") else None)
            self._stop_thread()                              # its chats are left as they are
            if hasattr(self.browser, "unpin"):
                for aid in self.get(other)["members"]:
                    self.browser.unpin(aid)
        with self._lock:
            self.active = mid
        self._ensure_sessions(mid)
        self._page_check(mid)
        dirty = [a for a, st in self.get(mid)["agents"].items() if st.get("issue") == "composer_not_clean"]
        if dirty:
            self._mutate(mid, lambda x: self._set_status(x, "paused", "paused: message box not empty", reason={
                "kind": "precheck", "agents": dirty, "t": _now()}))
            return

        def go(x):
            if not x.get("started"):
                x["started"] = True
                no = self._add_item(x, RELAY, "system", self._L(x)["open"], [x["host"]], label="open", priority=True)
                self._record({"kind": "meeting_event", "project_id": mid, "event": "open", "no": no,
                              "content": self._L(x)["open"], "targets": [x["host"]]})
            for st in x["agents"].values():                  # resume: unconfirmed deliveries are checked again
                if st.get("state") == "uncertain" and st.get("inflight") and not st.get("verify_until"):
                    st.update(verify_until=_now() + self.auto_verify_s, next_verify=0)
            budget_hit = self._budget_hit(x)
            self._set_status(x, "budget" if budget_hit else "running", "resumed" if x["status"] == "paused" else None)
        self._mutate(mid, go)
        self._start_thread(mid)

    def pause(self, mid):
        """No new deliveries. A reply already being generated is still captured and recorded."""
        self._mutate(mid, lambda x: self._set_status(x, "paused", "paused by the user")
                     if x["status"] in ("running", "budget", "ready") else None)

    def end(self, mid, note="ended by the user"):
        def fn(x):
            if x["status"] == "ended":
                return
            for aid, q in x["queues"].items():
                for no in q:
                    x["items"][str(no)]["to"][aid] = "cancelled"
                x["queues"][aid] = []
            self._set_status(x, "ended", note)
        self._mutate(mid, fn)
        self._record({"kind": "meeting_event", "project_id": mid, "event": "ended", "content": note})

    def reopen(self, mid):
        m = self.get(mid)
        if m["status"] != "ended":
            raise UserError("not_ended", "the meeting is not ended")

        def fn(x):
            self._set_status(x, "paused", "reopened")
            no = self._add_item(x, RELAY, "system", self._L(x)["reopened"], x["members"], label="reopened")
            self._record({"kind": "meeting_event", "project_id": mid, "event": "reopened", "no": no,
                          "content": self._L(x)["reopened"], "targets": x["members"]})
        self._mutate(mid, fn)
        if self.connected():
            self.start(mid)

    def rename(self, mid, title):
        title = (title or "").strip()
        if not title:
            raise UserError("need_text", "enter a title")
        self._mutate(mid, lambda x: (x.__setitem__("title", title[:120]), self._event(x, "renamed")))

    def archive(self, mid, archived=True):
        self._mutate(mid, lambda x: x.__setitem__("archived", bool(archived)))

    # -- the human -------------------------------------------------------------------
    def save_file(self, mid, name, data):
        """Store one attachment of the public chat (sent to each AI separately with the next
        message that carries it). Files are only stored and uploaded, never opened or run."""
        m = self.get(mid)
        name = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "_", os.path.basename(name or "").strip())[:120] or "file"
        if not data:
            raise UserError("empty_file", "the file is empty")
        if len(data) > MAX_FILE_BYTES:
            raise UserError("file_too_large", "files up to 20 MB")
        fid = "F" + secrets.token_hex(4)
        folder = os.path.join(self.data_dir, "attachments", m["id"])
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, fid + "_" + name)
        with open(path, "wb") as f:
            f.write(data)
        info = {"id": fid, "name": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "t": _now()}
        self._mutate(mid, lambda x: x.setdefault("files", {}).__setitem__(
            fid, dict(info, path=os.path.relpath(path, self.data_dir))))
        self._record(dict(info, kind="attachment", project_id=mid, file_id=fid))
        from .platforms import compat
        return dict(info, compat={a: compat(m["people"][a]["platform"], name, len(data)) for a in m["members"]})

    def say(self, mid, text, targets=None, files=None):
        """The human speaks: to every member, or to the @-named / chosen members only."""
        text = (text or "").strip()
        m = self.get(mid)
        ftargets = {}
        norm_files = []
        for f in (files or []):
            fid, to = (f.get("id"), f.get("targets")) if isinstance(f, dict) else (f, None)
            if fid in m.get("files", {}):
                norm_files.append(fid)
                if to:
                    ftargets[fid] = [a for a in to if a in m["members"]]
        files = norm_files
        if not text and files:
            text = "请查看附件。" if m["lang"] == "zh" else "Please see the attachment."
        if not text:
            raise UserError("need_text", "enter a message")
        names = {a: m["people"][a]["name"] for a in m["members"]}
        if targets:
            targets = [a for a in targets if a in m["members"]]
        else:
            ms = parse_mentions(text, names)
            targets = sorted({t for x in ms for t in x["targets"]}) if ms and not any(x["all"] for x in ms) else None
        if m["status"] == "ended":
            self.reopen(mid)
        recips = targets or list(m["members"])

        def fn(x):
            self._add_item(x, USER, "human", text, recips, priority=True, no=no)
            if files:
                it = x["items"][str(no)]
                it["files"] = files
                # an AI that is not a target of a file never receives it (nor a note about it)
                it["fstat"] = {a: {f: "pending" for f in files if a in ftargets.get(f, recips)} for a in recips}
                it["ftargets"] = {f: ftargets.get(f, list(recips)) for f in files}
            x["chain"] = 0                                  # the human breaks the AI-to-AI chain
            return no
        with self._lock:                                    # ledger first: a lost state save is repaired
            no = self._reserve_no(mid)
            self._record({"kind": "user_input", "project_id": mid, "sender": USER, "no": no,
                          "targets": targets, "content": text, "files": files, "file_targets": ftargets or None})
            try:
                self._mutate(mid, fn)
            except storage.StorageError as error:          # recorded: the router queues it (_reconcile)
                self._log_error(mid, error)
                self.storage_error = {"mid": mid, "error": str(error)[:200], "t": _now()}
        return no

    def set_goal(self, mid, goal):
        goal = (goal or "").strip()
        if not goal:
            raise UserError("need_goal", "enter the meeting goal")

        def fn(x):
            x["goal"] = goal
            txt = self._L(x)["goal_changed"].format(goal=goal)
            no = self._add_item(x, USER, "goal", txt, x["members"], label="goal", priority=True)
            x["chain"] = 0
            return no, txt
        with self._lock:
            no, txt = self._mutate(mid, fn)
            self._record({"kind": "user_input", "project_id": mid, "sender": USER, "no": no, "type": "goal",
                          "targets": None, "content": txt, "goal": goal})

    def set_host(self, mid, aid):
        m = self.get(mid)
        if aid not in m["members"]:
            raise UserError("not_participant", "not a member")
        if aid == m["host"]:
            return

        def fn(x):
            x["host"] = aid
            L = self._L(x)
            txt = L["host_changed"].format(who=x["people"][aid]["name"])
            no = self._add_item(x, RELAY, "system", txt, [a for a in x["members"] if a != aid], label="host")
            no2 = self._add_item(x, RELAY, "system", txt + "\n" + L["you_host"] + "\n" + L["host_cmds"], [aid],
                                 label="host", priority=True)
            self._event(x, "host -> %s" % aid)
            return [(no, txt, [a for a in x["members"] if a != aid]), (no2, txt, [aid])]
        with self._lock:
            for no, txt, to in self._mutate(mid, fn):
                self._record({"kind": "meeting_event", "project_id": mid, "event": "host", "no": no, "host": aid,
                              "content": txt, "targets": to})

    def replace(self, mid, old, new):
        """Swap a member for another registered AI. History is kept; the newcomer receives the
        intro and the latest originals. An unresolved send to the old member blocks it."""
        m, known = self.get(mid), self.registry.all()
        if old not in m["members"] or new not in known or new in m["members"]:
            raise UserError("bad_replace", "choose a member to replace and a new AI")
        if self._agent(m, old)["state"] in ("sending", "uncertain"):
            raise UserError("resolve_uncertain_first", "first answer whether the last message to it arrived")
        if known[new]["name"].strip().lower() in {m["people"][a]["name"].strip().lower() for a in m["members"] if a != old}:
            raise UserError("duplicate_names", "give each member a different name")

        def fn(x):
            L = self._L(x)
            x["members"] = [new if a == old else a for a in x["members"]]
            x["former"][old] = {"t": _now(), "by": new}
            for no in x["queues"].get(old, []):
                x["items"][str(no)]["to"][old] = "cancelled"
            x["queues"][old] = []
            x["people"][new] = {"name": known[new]["name"], "platform": known[new]["platform"],
                                "duty": x["people"][old].get("duty") or known[new].get("role", "")}
            if x["host"] == old:
                x["host"] = new
            x["bindings"][new] = None
            x["sessions"][new] = {"intro": False, "state": "new", "since_seq": self._ledger_max_seq()}
            x["agents"].pop(new, None)
            self._agent(x, new)
            x["queues"][new] = []
            txt = L["joined"].format(who=known[new]["name"], old=x["people"][old]["name"])
            others = [a for a in x["members"] if a != new]
            no = self._add_item(x, RELAY, "system", txt, others, label="joined")
            ctx = self._context_text(x)
            no2 = self._add_item(x, RELAY, "system", txt + "\n\n" + ctx, [new], label="context", priority=True)
            self._event(x, "replaced %s by %s" % (old, new))
            return [(no, txt, others), (no2, txt + "\n\n" + ctx, [new])]
        with self._lock:
            for no, txt, to in self._mutate(mid, fn):
                self._record({"kind": "meeting_event", "project_id": mid, "event": "member", "no": no, "old": old,
                              "new": new, "content": txt, "targets": to})
        if self.active == mid and self.connected():
            self._ensure_sessions(mid)

    def _context_text(self, x, rebuilt=False):
        L = self._L(x)
        public = [it for it in sorted(x["items"].values(), key=lambda i: i["no"]) if it["kind"] in ("human", "reply", "goal")]
        last = public[-CONTEXT_ITEMS:]
        parts = ([L["rebuilt"]] if rebuilt else []) + [L["context"].format(n=len(last), total=len(public))]
        parts += [self._head(x, it) + "\n" + it["text"] for it in last]
        return "\n\n".join(parts)

    def rebuild_session(self, mid, aid):
        """The agent's chat could not be restored: start a new chat for it with the meeting's
        context, explicitly labelled as rebuilt."""
        m = self.get(mid)
        if aid not in m["members"]:
            raise UserError("not_participant", "not a member")

        def fn(x):
            x["bindings"][aid] = None
            x["sessions"][aid] = {"intro": False, "state": "new", "rebuilt": True,
                                  "since_seq": self._ledger_max_seq()}
            self._agent(x, aid).update(state="idle", issue=None, detail=None)
            ctx = self._context_text(x, rebuilt=True)
            no = self._add_item(x, RELAY, "system", ctx, [aid], label="rebuilt", priority=True)
            x["queues"][aid].remove(no)
            x["queues"][aid].insert(0, no)
            return no, ctx
        with self._lock:
            no, ctx = self._mutate(mid, fn)
            self._record({"kind": "meeting_event", "project_id": mid, "event": "context_rebuilt", "no": no,
                          "content": ctx, "targets": [aid]})
        if self.active == mid and self.connected():
            self._ensure_sessions(mid)

    def request(self, mid, what):
        """Human buttons: ask the host for the final plan or a stage summary (priority, also
        delivered when the budget is used up)."""
        if what not in ("final", "summary"):
            raise UserError("bad_request", "unknown request")
        m = self.get(mid)
        if m["status"] == "ended":
            self.reopen(mid)

        def fn(x):
            txt = self._L(x)["req_" + what]
            return self._add_item(x, USER, "request", txt, [x["host"]], label=what, priority=True), txt, x["host"]
        with self._lock:
            no, txt, host = self._mutate(mid, fn)
            self._record({"kind": "user_input", "project_id": mid, "sender": USER, "no": no, "type": "request_" + what,
                          "targets": [host], "content": txt})

    def extend_budget(self, mid, more_ai=10, more_min=10):
        def fn(x):
            b = x["budget"]
            b["max_ai"] = max(b["max_ai"], x["ai_count"]) + int(more_ai)
            b["minutes"] = max(b["minutes"], int(self._elapsed_min(x)) + 1) + int(more_min)
            x["chain"] = 0
            self._event(x, "budget extended", show=True)
            if x["status"] == "budget":
                self._set_status(x, "running", "continued by the user")
        self._mutate(mid, fn)

    def retry(self, mid, aid):
        """Clear an agent's error (e.g. its tab is open again). If it was waiting for a reply,
        reading continues; nothing is re-sent."""
        def fn(x):
            st = self._agent(x, aid)
            if st["state"] != "error":
                return
            if str(st.get("issue")).startswith("session_"):
                return                                       # handled by _ensure_sessions below
            if st.get("issue") == "attachment_failed":
                for no in x["queues"].get(aid, []):
                    fs = x["items"][str(no)].get("fstat", {}).get(aid, {})
                    for f, v in fs.items():
                        if v == "failed":
                            fs[f] = "pending"
            if st.get("issue") == "internal_error":         # back to what the ledger says it was doing
                state = self._resume_state(mid, aid)
            else:
                state = "generating" if st.get("issue") == "no_reply" else "idle"
            st.update(state=state, issue=None, detail=None, since=_now(), retries=0, next_try=0)
        self._mutate(mid, fn)
        if self.active == mid and self.connected():
            self._ensure_sessions(mid, only=[aid])
        m = self.get(mid)
        if m["status"] in ("running", "budget"):
            self._start_thread(mid)

    def resolve_uncertain(self, mid, aid, arrived):
        """The human looked at the chat: the unconfirmed delivery did / did not arrive."""
        self._resolve(mid, aid, arrived, "confirmed by the user in the console")

    def _resolve(self, mid, aid, arrived, reason, evidence=None):
        with self._project_lock(mid):
            m = self.get(mid)
            st = self._agent(m, aid)
            inf = st.get("inflight")
            if st["state"] != "uncertain" or not inf:
                raise UserError("no_uncertain", "no unconfirmed message for this AI")
            msg_id = "m-" + inf["nonce"]
            recs = file_log.read_records(self.log_path)
            if not any(r.get("kind") == "send_reconciled" and r.get("message_id") == msg_id for r in recs):
                if not any(r.get("kind") == "send_uncertain" and r.get("message_id") == msg_id for r in recs):
                    file_log.mark_uncertain(self.log_path, msg_id, reason="outcome unknown")
                file_log.send_reconciled(self.log_path, msg_id, "sent" if arrived else "failed",
                                         reason=reason, evidence=evidence)
            if arrived:
                if isinstance(evidence, dict) and evidence.get("turns"):
                    inf = dict(inf, page_turns=evidence["turns"])
                self._record_sent(mid, aid, inf)
            self._mutate(mid, lambda x: self._settle(x, aid, "delivered" if arrived else "requeue"))
        m = self.get(mid)
        if m["status"] in ("running", "budget", "paused"):
            self._start_thread(mid)

    def approve(self, mid, art_id, approved=True):
        def fn(x):
            for a in x["artifacts"]:
                if a["id"] == art_id:
                    a["approved"] = bool(approved)
                    return a
            raise UserError("not_found", "outcome not found")
        a = self._mutate(mid, fn)
        self._record({"kind": "artifact_approval", "project_id": mid, "artifact_id": art_id,
                      "approved": bool(approved), "by": USER})
        return a

    # -- ledger writes ---------------------------------------------------------------
    def _turn(self, mid, records=None):
        records = records if records is not None else file_log.read_records(self.log_path)
        return max([r.get("turn_number", 0) for r in file_log.project_view(records, mid)["effective"]] or [0])

    def _record_sent(self, mid, aid, inf):
        sub = (getattr(self.browser, "last_submit", None) or {}).get(aid) or {}
        self._record({"kind": "message", "project_id": mid, "message_id": "m-" + inf["nonce"],
                      "send_nonce": inf["nonce"], "sender": file_log.MULTI_SENT_SENDER, "recipient": aid,
                      "items": inf["items"], "turn_number": self._turn(mid) + 1, "content": inf["text"],
                      "status": "sent", "submit_method": sub.get("method") if sub.get("nonce") == inf["nonce"] else None,
                      "page_turns": inf.get("page_turns") or (sub.get("after") if sub.get("nonce") == inf["nonce"] else None)})

    def _settle(self, x, aid, outcome, issue=None, detail=None, retry_in=None, before=None):
        """Apply a delivery outcome to the agent and the messages it carried."""
        st = self._agent(x, aid)
        inf = st.get("inflight") or {"items": [], "nonce": None}
        if outcome == "delivered":
            for no in inf["items"]:
                it = x["items"][str(no)]
                it["to"][aid] = "delivered"
                if aid in it.get("lat", {}) and aid in it.get("sent_at", {}):   # until the page showed it
                    it.setdefault("dlat", {})[aid] = round(_now() - it["sent_at"][aid] + it["lat"][aid], 3)
            if inf.get("intro"):
                x["sessions"][aid]["intro"] = True
            if inf.get("notes"):
                x["long_notes"] = [n for n in x["long_notes"] if n not in inf["notes"]]
            sub = (getattr(self.browser, "last_submit", None) or {}).get(aid) or {}
            seen = sub.get("attach_seen") if sub.get("nonce") == inf.get("nonce") else None
            for no, f in inf.get("files", []):
                fs = x["items"][str(no)]["fstat"][aid]
                if fs.get(f) == "attached":
                    fs[f] = "sent" if seen is not None and seen >= len(inf.get("files", [])) else "sent_unverified"
            st.update(state="generating", since=_now(), inflight=None, retries=0, issue=None, detail=None,
                      sent_nonce=inf["nonce"], busy_retries=0, fail_reason=None, attach_checks=0)
        elif outcome == "uncertain":
            for no in inf["items"]:
                x["items"][str(no)]["to"][aid] = "uncertain"
            for no, f in inf.get("files", []):
                if x["items"][str(no)]["fstat"][aid].get(f) == "attached":
                    x["items"][str(no)]["fstat"][aid][f] = "uncertain"
            # first verified automatically in the background (page reads only); the user is asked
            # only if that cannot decide within AUTO_VERIFY_S
            st.update(state="uncertain", since=_now(), issue="uncertain", detail=detail,
                      verify_until=_now() + self.auto_verify_s, next_verify=0, verify_before=before,
                      verify_reason=None)
            self._event(x, "verifying_delivery", agent=aid)
        else:                                               # definitely not sent: back to the front of its queue
            if str(detail or "").startswith("no_tab_for_site") or issue:
                for no, f in inf.get("files", []):           # the composer (and its upload) may be gone
                    if x["items"][str(no)]["fstat"][aid].get(f) == "attached":
                        x["items"][str(no)]["fstat"][aid][f] = "pending"
            q = x["queues"].setdefault(aid, [])
            for no in reversed(inf["items"]):
                if aid in x["items"][str(no)]["to"] and no not in q:
                    if x["items"][str(no)]["to"][aid] != "cancelled":
                        x["items"][str(no)]["to"][aid] = "queued"
                        q.insert(0, no)
            st.update(inflight=None, since=_now())
            if issue:
                st.update(state="error", issue=issue, detail=detail)
                self._event(x, "%s: %s" % (issue, detail or ""), show=True, agent=aid)
            else:
                st.update(state="idle", issue=None, detail=None, next_try=_now() + (retry_in or 0))

    # -- the router ------------------------------------------------------------------
    def _start_thread(self, mid):
        with self._lock:
            if self.active != mid:
                return
            if self._thread and self._thread.is_alive() and self._thread.mid == mid:
                return
            self._gen += 1
            t = threading.Thread(target=self._run, args=(mid, self._gen), daemon=True)
            t.mid = mid
            self._thread = t
            t.start()

    def _stop_thread(self):
        with self._lock:
            self._gen += 1
            t = self._thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=90)

    def _run(self, mid, gen):
        while gen == self._gen and self.active == mid:
            try:
                self._reconcile(mid)                         # a lost state save is repaired first
                with self._lock:                             # exit decision is atomic with _start_thread
                    m = self.get(mid)
                    live = m["status"] in ("running", "budget")
                    busy = [a for a, s in m["agents"].items() if s["state"] in ("generating",)]
                    verifying = [a for a, s in m["agents"].items() if s["state"] == "uncertain"
                                 and s.get("verify_until") and s.get("inflight")]   # incl. one last check
                    if not live and not busy and not verifying:
                        if self._thread is threading.current_thread():
                            self._thread = None
                        return
                if not self.connected():
                    if live:
                        self._mutate(mid, lambda x: self._set_status(x, "paused", "paused: browser disconnected",
                                                                     reason={"kind": "disconnected", "t": _now()}))
                    return
                for aid in verifying:
                    if gen == self._gen and _now() >= (m["agents"][aid].get("next_verify") or 0):
                        self._isolated(mid, aid, "verify", self._auto_verify, mid, aid)
                for aid in busy:
                    if gen != self._gen:
                        return
                    if self._isolated(mid, aid, "read_reply", self._poll, mid, aid):   # a reply: forward it now
                        self._deliver_all(mid, gen)
                self._deliver_all(mid, gen)
                self.storage_error = None
            except _Blocked:
                try:
                    self._mutate(mid, lambda x: self._set_status(x, "blocked", "unrecorded step: click Recover"))
                except OSError:
                    pass
                return
            except OSError as error:                         # e.g. Windows refused a file replace (WinError 5)
                # the state on disk is the last good one; the ledger has every message. Wait and
                # repair (_reconcile) on the next pass. No send is retried because of this.
                self._log_error(mid, error)
                self.storage_error = {"mid": mid, "error": str(error)[:200], "t": _now()}
                time.sleep(2)
                continue
            except Exception as error:                       # never die silently
                self._log_error(mid, error)
                try:
                    self._mutate(mid, lambda x, e=error: (self._event(x, "router error: " + str(e)[:160], show=True),
                                                           self._set_status(x, "paused", "paused: error", reason={
                                                               "kind": "error", "stage": "router",
                                                               "error": type(e).__name__, "t": _now()})))
                except OSError as e2:
                    self.storage_error = {"mid": mid, "error": str(e2)[:200], "t": _now()}
                return

    def _isolated(self, mid, aid, stage, fn, *args):
        """Run one AI's step; an unexpected error is logged (sanitized traceback) and becomes THAT AI's
        issue with the platform, the stage and the error type - the meeting and the other AI go on.
        An AI caught mid-send is settled from the ledger by _reconcile (never re-sent blindly)."""
        try:
            return fn(*args)
        except (_Blocked, OSError):
            raise
        except Exception as error:
            self._log_error(mid, error)

            def mark(x):
                st = self._agent(x, aid)
                if st["state"] in ("idle", "generating", "error"):
                    st.update(state="error", issue="internal_error",
                              detail="%s:%s" % (stage, type(error).__name__), since=_now())
                self._event(x, "internal_error", show=True, agent=aid, stage=stage, error=type(error).__name__)
            self._mutate(mid, mark)
            return None
            time.sleep(self.poll_s)

    def _log_error(self, mid, error):
        """Sanitized traceback, in memory (diagnostics) and in relay_data/logs/errors.jsonl."""
        rec = dict(sanitized_trace(error), mid=mid, t=_now())
        self.error_log = (self.error_log + [rec])[-50:]
        try:
            folder = os.path.join(self.data_dir, "logs")
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, "errors.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def _auto_verify(self, mid, aid):
        """Settle an unconfirmed delivery from the chat itself, without the user:
        - the chat's newest user message is our text (after the turn count seen before submit,
          when known) -> delivered (ledger: send_reconciled 'sent' with the evidence), the
          AI is then 'replying' and its reply is read as usual;
        - no new user message and the message box still holds exactly our text -> proven not
          sent: the box is emptied, the delivery goes back to the queue (a normal new send);
        - otherwise checked again every few seconds; after AUTO_VERIFY_S the user is asked.
        Nothing is re-sent while the outcome is unknown; no tab is activated."""
        m = self.get(mid)
        st = m["agents"][aid]
        inf = st["inflight"]
        verify = getattr(self.browser, "verify_delivery", None)
        if verify is None:
            res, ev = None, "no_verifier"
        else:
            res, ev = verify(aid, inf["text"], st.get("verify_before"))
        log = getattr(self.browser, "_delivery", None)
        if log:
            log(aid, inf["nonce"], "auto_verify:" + (res or "undecided"), ev)
        if res == "sent":
            self._resolve(mid, aid, True, "verified automatically in the chat", evidence=ev)
            self._mutate(mid, lambda x: self._event(x, "delivery_verified", agent=aid))
            return
        if res == "not_sent_candidate":
            def seen(x):
                a = self._agent(x, aid)
                a["ns_count"] = a.get("ns_count", 0) + 1
                a.setdefault("ns_since", _now())
                return a["ns_count"], _now() - a["ns_since"], _now() - (a.get("since") or _now())
            count, held, waited = self._mutate(mid, seen)
            # proven only when the page has been idle with our text still in the box for
            # NOT_SENT_HOLD_S over several checks (a delayed submit would add a user turn or empty
            # the box); otherwise keep checking
            res = "not_sent" if count >= self.not_sent_checks and held >= self.not_sent_hold_s else None
            ev = dict(ev, checks=count, held_s=round(held, 1)) if res else "not_sent_candidate_%d" % count
        else:
            self._mutate(mid, lambda x: (self._agent(x, aid).pop("ns_count", None),
                                         self._agent(x, aid).pop("ns_since", None)))
        if res == "not_sent":
            try:
                cleared = self.browser.clear_composer(aid, inf["text"])
            except Exception:
                cleared = False
            if cleared:
                self._resolve(mid, aid, False, "verified automatically: not sent (message box held the text)",
                              evidence=ev)
                self._mutate(mid, lambda x: self._event(x, "delivery_not_sent_requeued", agent=aid))
                return
            ev = "composer_not_cleared"

        def later(x):
            a = self._agent(x, aid)
            a.update(next_verify=_now() + self.verify_every_s, verify_reason=str(ev)[:80])
            # the site emptied the box but our message never appeared and the page is idle: this is
            # not proof of anything, so nothing is re-sent; the user is asked early with that
            # specific state instead of a silent 5-minute wait
            if str(ev).endswith("_composer_empty_idle"):
                a.setdefault("empty_idle_since", _now())
                if _now() - a["empty_idle_since"] >= self.submitted_no_turn_s:
                    a.update(verify_until=None, detail="submitted_no_turn")
                    self._event(x, "submitted_no_turn", show=True, agent=aid)
                    return
            else:
                a.pop("empty_idle_since", None)
            if _now() > (a.get("verify_until") or 0):
                a["verify_until"] = None                     # now the user decides
                self._event(x, "uncertain", show=True, agent=aid)
        self._mutate(mid, later)

    def _deliver_all(self, mid, gen):
        m = self.get(mid)
        if m["status"] in ("running", "budget"):
            for aid in list(m["members"]):
                if gen == self._gen:
                    self._isolated(mid, aid, "send", self._deliver, mid, aid)

    def _budget_hit(self, m):
        b = m["budget"]
        return m["ai_count"] >= b["max_ai"] or m["chain"] >= b["chain"] or self._elapsed_min(m) >= b["minutes"]

    def _head(self, m, it):
        L = self._L(m)
        return L["head"].format(no=it["no"], who=self._who(m, it["from"]), hm=time.strftime("%H:%M", time.localtime(it["t"])))

    def _compose(self, m, aid, nos):
        L = self._L(m)
        parts, intro = [], not m["sessions"][aid].get("intro")
        if intro:
            people = ("、" if m["lang"] == "zh" else ", ").join(self._who(m, a) for a in m["members"])
            mode = L["modes"][m["mode"]].format(rules=m.get("rules") or L["none"])
            parts.append(L["intro"].format(goal=m["goal"], people=people, me=self._who(m, aid), mode=mode,
                                           chars=m["budget"]["chars"]))
            if m.get("rules") and m["mode"] != "custom":
                parts.append(L["extra_rules"].format(rules=m["rules"]))
            if aid == m["host"]:
                parts.append(L["host_cmds"])
        for no in nos:
            it = m["items"][str(no)]
            parts.append(self._head(m, it) + "\n" + it["text"])
        notes = []
        if aid == m["host"]:
            for no in m.get("long_notes", []):
                it = m["items"][str(no)]
                notes.append(no)
                parts.append(L["long"].format(no=no, who=self._who(m, it["from"]), n=len(it["text"]),
                                              chars=m["budget"]["chars"]))
        free = any(m["items"][str(n)].get("label") == "final" for n in nos)
        parts.append((L["footer_free"] if free else L["footer"]).format(me=self._who(m, aid), chars=m["budget"]["chars"]))
        return "\n\n".join(parts), intro, notes

    def _deliver(self, mid, aid):
        def plan(x):
            st = self._agent(x, aid)
            q = x["queues"].get(aid) or []
            if st["state"] != "idle" or not q or _now() < st.get("next_try", 0) or aid not in x["members"]:
                return None
            if x["status"] == "running" and self._budget_hit(x) and not all(x["items"][str(n)]["priority"] for n in q):
                self._set_status(x, "budget", "budget reached")
            nos = [n for n in q if x["status"] == "running" or x["items"][str(n)]["priority"]]
            if not nos:
                return None
            text, intro, notes = self._compose(x, aid, nos)
            nonce = secrets.token_hex(8)
            st.update(state="sending", since=_now(), inflight={"nonce": nonce, "text": text, "items": nos,
                                                               "intro": intro, "notes": notes})
            x["queues"][aid] = [n for n in q if n not in nos]
            for n in nos:                                    # forward-start latency: from when the message
                it = x["items"][str(n)]                       # existed AND this agent was free to take it
                it["to"][aid] = "sending"
                it["sent_at"][aid] = _now()
                it.setdefault("lat", {})[aid] = round(_now() - max(it["t"], st.get("since") or it["t"]), 3)
            return dict(st["inflight"])
        inf = self._mutate(mid, plan)
        if not inf:
            return
        inf = self._upload(mid, aid, inf)
        if inf.get("blocked") == "checking":                 # upload given to the page, not confirmed yet
            def again(x):
                st = self._agent(x, aid)
                n = st.get("attach_checks", 0) + 1
                if n <= self.attach_checks_max:
                    self._settle(x, aid, "requeue", retry_in=self.attach_check_every_s)
                    st["attach_checks"] = n
                    return
                st["attach_checks"] = 0
                for no in inf["items"]:                      # still not shown: the user decides
                    fs = x["items"][str(no)].get("fstat", {}).get(aid, {})
                    for f, v in fs.items():
                        if v == "checking":
                            fs[f] = "failed"
                self._settle(x, aid, "requeue", issue="attachment_failed", detail="upload_not_shown_on_page")
            self._mutate(mid, again)
            return
        if inf.get("blocked"):                               # an attachment did not make it: not submitted
            self._mutate(mid, lambda x: self._settle(x, aid, "requeue", issue="attachment_failed", detail=inf["blocked"]))
            return
        with self._project_lock(mid):
            res = self.adapter.send(aid, inf["text"], mid, nonce=inf["nonce"])
            if res.get("ok"):
                self._record_sent(mid, aid, inf)
        err = str(res.get("error") or "")
        if res.get("ok"):
            self._mutate(mid, lambda x: self._settle(x, aid, "delivered"))
        elif err == "manual_recovery_required":
            self._mutate(mid, lambda x: self._settle(x, aid, "requeue"))
            raise _Blocked()
        elif res.get("uncertain") or res.get("delivery") == "uncertain":
            sub = (getattr(self.browser, "last_submit", None) or {}).get(aid) or {}
            before = sub.get("before") if sub.get("nonce") == inf["nonce"] else None
            self._mutate(mid, lambda x: self._settle(x, aid, "uncertain", detail=err, before=before))
        elif err == "send_button_disabled_streaming":         # still answering / box not usable yet: wait
            def wait(x):
                st = self._agent(x, aid)
                n = st.get("busy_retries", 0) + 1
                if n > self.busy_retry_max:                  # about 2 minutes: say so instead of waiting silently
                    st["busy_retries"] = 0
                    self._settle(x, aid, "requeue", issue="not_sent", detail="composer_not_ready")
                else:
                    self._settle(x, aid, "requeue", retry_in=3)
                    st["busy_retries"] = n
            self._mutate(mid, wait)
        elif err.startswith("agent_unavailable"):
            self._mutate(mid, lambda x: self._settle(x, aid, "requeue", issue="unavailable", detail=err))
        elif err == "composer_has_other_text":                # the user's own draft: never touched, say so
            self._mutate(mid, lambda x: self._settle(x, aid, "requeue", issue="composer_has_other_text", detail=err))
        else:                                                # definitely not sent: a few spaced retries
            fill = (getattr(self.browser, "last_fill", None) or {}).get(aid) or {}
            why = fill.get("error") if fill.get("nonce") == inf["nonce"] else None

            def fn(x):
                st = self._agent(x, aid)
                n = st.get("retries", 0)
                same = why and st.get("fail_reason") == why
                st["fail_reason"] = why
                if same:                                     # the same cause twice in a row: stop and say why
                    self._settle(x, aid, "requeue", issue="send_button_missing" if str(why).startswith("send_button")
                                 else "fill_failed", detail=why)
                    st["retries"] = 0
                    return
                if n < 3:
                    self._settle(x, aid, "requeue", retry_in=2 * 2 ** n)
                    st["retries"] = n + 1
                else:
                    self._settle(x, aid, "requeue", issue="not_sent", detail=err)
            self._mutate(mid, fn)

    def _upload(self, mid, aid, inf):
        """Attachments carried by this delivery, uploaded to THIS AI's chat before the text. Each AI
        has its own status per file. A file that is not accepted by the platform or did not
        upload (no page evidence) BLOCKS this delivery: the message is not submitted, the user sees
        why and can retry the upload or choose to send without that file ("skipped")."""
        m = self.get(mid)
        carried = [(no, f) for no in inf["items"] for f in m["items"][str(no)].get("files", [])
                   if f in m["items"][str(no)].get("fstat", {}).get(aid, {})]
        if not carried:
            return inf
        from .platforms import compat
        L, plat = self._L(m), m["people"][aid]["platform"]
        notes, result, why_of, blocked, base_of = [], {}, {}, None, {}
        for no, fid in carried:
            info, cur = m["files"][fid], m["items"][str(no)]["fstat"][aid][fid]
            if cur == "skipped":
                notes.append(L["file_skipped"].format(name=info["name"]))
            elif cur in ("failed", "unsupported"):
                blocked = blocked or cur
            elif cur == "checking":                          # given to the page, evidence not seen yet:
                base = m["items"][str(no)].get("fbase", {}).get(aid, {}).get(fid)   # look again, never re-add
                recheck = getattr(self.browser, "attach_recheck", None)
                if base is not None and recheck and recheck(aid, info["name"], base):
                    result[(no, fid)] = "attached"
                    notes.append(L["file_ok"].format(name=info["name"]))
                else:
                    blocked = blocked or "checking"
            elif cur == "attached":                          # already in the message box (earlier try)
                result[(no, fid)] = "attached"
                notes.append(L["file_ok"].format(name=info["name"]))
            elif cur == "pending":
                cp = compat(plat, info["name"], info["size"])
                if cp["action"] == "reject":
                    result[(no, fid)], why_of[(no, fid)], blocked = "unsupported", cp["reason"], blocked or cp["reason"]
                    continue
                base = m["items"][str(no)].get("fbase", {}).get(aid, {}).get(fid)
                recheck = getattr(self.browser, "attach_recheck", None)
                if base is not None and recheck and recheck(aid, info["name"], base):
                    result[(no, fid)] = "attached"           # the earlier upload IS in the box: not added again
                    notes.append(L["file_ok"].format(name=info["name"]))
                    continue
                attach = getattr(self.browser, "attach", None)
                path, convert = os.path.join(self.data_dir, info["path"]), None
                if cp["action"] == "convert":
                    self._mutate(mid, lambda x: x["items"][str(no)]["fstat"][aid].__setitem__(fid, "converting"))
                    if cp["to"] == "image/jpeg" and info["name"].lower().endswith((".heic", ".heif")):
                        path = self._convert_heic(path)          # Pillow + pillow-heif; the original is kept
                        if path is None:
                            result[(no, fid)], why_of[(no, fid)], blocked = "failed", "convert_failed", blocked or "convert_failed"
                            continue
                    else:
                        convert = cp["to"]                       # decoded + re-encoded in the page by Chrome
                self._mutate(mid, lambda x: x["items"][str(no)]["fstat"][aid].__setitem__(fid, "uploading"))
                if attach is None:
                    why = "upload_not_available"
                elif convert:
                    why = attach(aid, path, convert=convert)
                else:
                    why = attach(aid, path)
                if why is None:
                    result[(no, fid)] = "attached"
                    notes.append(L["file_ok"].format(name=info["name"]))
                else:
                    la = (getattr(self.browser, "last_attach", None) or {}).get(aid) or {}
                    if why in ("upload_not_shown_on_page", "upload_timeout") and la.get("base") is not None:
                        # the page got the file but did not (yet) show it as we expect: check again
                        # later with the same baseline instead of adding the file a second time
                        result[(no, fid)], why_of[(no, fid)], blocked = "checking", why, blocked or "checking"
                        base_of[(no, fid)] = la["base"]
                    else:
                        result[(no, fid)], why_of[(no, fid)], blocked = "failed", why, blocked or why

        def fn(x):
            for (no, fid), v in result.items():
                x["items"][str(no)]["fstat"][aid][fid] = v
                if (no, fid) in why_of:
                    x["items"][str(no)].setdefault("fwhy", {}).setdefault(aid, {})[fid] = why_of[(no, fid)]
                if (no, fid) in base_of:
                    x["items"][str(no)].setdefault("fbase", {}).setdefault(aid, {})[fid] = base_of[(no, fid)]
            st = self._agent(x, aid)
            if blocked:
                return {"blocked": blocked}
            st["inflight"]["text"] = inf["text"] + ("\n\n" + "\n".join(notes) if notes else "")
            st["inflight"]["files"] = [[no, f] for (no, f) in carried if result.get((no, f)) == "attached"]
            return dict(st["inflight"])
        out = self._mutate(mid, fn)
        for (no, fid), v in result.items():
            self._record({"kind": "attachment_status", "project_id": mid, "file_id": fid, "agent": aid, "no": no,
                          "status": v, "reason": why_of.get((no, fid))})
        return out

    def _convert_heic(self, path):
        """HEIC / HEIF -> JPEG (quality 95, full size) with Pillow + pillow-heif; a new file next to
        the original, which is kept. None if the converter is missing or the image cannot be read."""
        try:
            import pillow_heif
            from PIL import Image
            pillow_heif.register_heif_opener()
            out = os.path.splitext(path)[0] + ".converted.jpg"
            if not os.path.isfile(out):
                with Image.open(path) as im:
                    im.convert("RGB").save(out, "JPEG", quality=95)
            return out
        except Exception:
            return None

    def skip_files(self, mid, aid):
        """The user chose to send to this AI without the files that failed / are not accepted."""
        def fn(x):
            for no in x["queues"].get(aid, []):
                fs = x["items"][str(no)].get("fstat", {}).get(aid, {})
                for f, v in fs.items():
                    if v in ("failed", "unsupported"):
                        fs[f] = "skipped"
            st = self._agent(x, aid)
            if st["state"] == "error" and st.get("issue") == "attachment_failed":
                st.update(state="idle", issue=None, detail=None, next_try=0)
        self._mutate(mid, fn)
        if self.get(mid)["status"] in ("running", "budget"):
            self._start_thread(mid)

    def _poll(self, mid, aid):
        m = self.get(mid)
        st = m["agents"][aid]
        with self._project_lock(mid):
            res = self.adapter.read_latest(aid, mid)
            if res.get("ok") and res.get("found") and not res.get("streaming"):
                self._take_reply(mid, aid, res)
                return True
        err = str(res.get("error") or "")
        if err == "manual_recovery_required":
            raise _Blocked()
        if err.startswith("agent_unavailable"):
            self._mutate(mid, lambda x: self._agent(x, aid).update(state="error", issue="unavailable", detail=err))
            self._mutate(mid, lambda x: self._event(x, "unavailable: " + err, show=True, agent=aid))
            return
        if err == "consumption_record_failed":               # e.g. a reply larger than the ledger accepts
            self._mutate(mid, lambda x: (self._agent(x, aid).update(state="error", issue="record_failed", detail=err),
                                         self._event(x, "record_failed", show=True, agent=aid)))
            return
        attention = "choice" if err == "answer_choice_required" else None   # ChatGPT shows two answers
        comp = (getattr(self.browser, "last_completion", None) or {}).get(aid)
        lost = err.startswith(("chat_tab_not_found", "chat_url_changed", "tab_bound", "chat_tab_ambiguous"))

        def fn(x):
            a = self._agent(x, aid)
            a.update(last_error=err or None, attention=attention,
                     completion={"reason": comp["reason"], "t": comp["t"]} if comp else None)
            if lost and not a.get("tab_lost_since"):
                a["tab_lost_since"] = _now()
            elif not lost:
                a.pop("tab_lost_since", None)
            return lost and _now() - a["tab_lost_since"] > 20
        if self._mutate(mid, fn):                            # the tab is gone or navigated: verified search only
            self._mutate(mid, lambda x: self._agent(x, aid).pop("tab_lost_since", None))
            self._ensure_sessions(mid, only=[aid])
        if _now() - st.get("since", _now()) > self.reply_timeout_s:
            self._mutate(mid, lambda x: (self._agent(x, aid).update(state="error", issue="no_reply",
                                                                     detail=st.get("last_error")),
                                         self._event(x, "no_reply", show=True, agent=aid)))

    def _take_reply(self, mid, aid, res):
        """Record a final reply (inside the project lock) and route it."""
        records = file_log.read_records(self.log_path)
        op = next((r for r in reversed(records) if r.get("kind") == "adapter_op" and r.get("nonce") == res["nonce"]), {})
        reply_to = str(op.get("detail") or "")[len("final:"):] or None
        self._store_reply(mid, aid, res["nonce"], reply_to, res.get("origin"), res["content"], records)

    def _store_reply(self, mid, aid, read_nonce, reply_to, origin, content, records, recovered_from=None):
        with self._lock:
            m = self.get(mid)
            no = self._reserve_no(mid, records)
            rec = {"kind": "message", "project_id": mid, "message_id": "m-" + read_nonce, "read_nonce": read_nonce,
                   "reply_to_nonce": reply_to, "origin": origin, "sender": aid,
                   "sender_name": m["people"].get(aid, {}).get("name"), "host": aid == m["host"], "no": no,
                   "msg_type": "reply", "turn_number": self._turn(mid, records) + 1, "content": content,
                   "status": "received"}
            if recovered_from:
                rec["recovered_from_seq"] = recovered_from
            self._record(rec)                               # authoritative; the state follows
            self._mutate(mid, lambda x: self._route(x, aid, content, no=no, read_nonce=read_nonce))

    def _route(self, x, aid, content, no=None, read_nonce=None):
        is_member = aid in x["members"]
        cmd = parse_command(content)
        if cmd and (not is_member or aid != x["host"]):
            self._event(x, "ignored command /%s from a non-host" % cmd[0], show=True, agent=aid)
            cmd = None
        others = [a for a in x["members"] if a != aid] if is_member and x["status"] != "ended" else []
        kind = "reply"
        if cmd and cmd[0] == "final":
            others, kind = [], "final"
        no = self._add_item(x, aid, kind, content, others, no=no)
        it = x["items"][str(no)]
        it["read_nonce"] = read_nonce
        st = self._agent(x, aid)
        st.update(state="idle", since=_now(), retries=0, next_try=0, issue=None, detail=None, last_error=None,
                  attention=None)
        if not is_member:
            it["former"] = True
        if cmd and cmd[0] in ("topic", "close"):
            it["cmd"] = cmd[0]
            topics = x.setdefault("topics", [])
            if topics and topics[-1]["status"] == "open":
                topics[-1].update(status="closed", closed_no=no)
            if cmd[0] == "topic":
                topics.append({"title": (cmd[1] or cmd[2].splitlines()[0])[:120], "no": no, "status": "open", "t": _now()})
            self._event(x, "topic_" + cmd[0], show=True, agent=aid)
            cmd = None
        if cmd:
            c, arg, body = cmd
            if c == "final":
                art_kind, title = "final", (arg or ("最终方案" if x["lang"] == "zh" else "Final plan"))
            elif c == "summary":
                art_kind, title = "summary", (arg or ("阶段总结" if x["lang"] == "zh" else "Stage summary"))
            else:
                words = arg.split(None, 1)
                art_kind = words[0].lower() if words and words[0].lower() in ARTIFACT_KINDS[2:] else "plan"
                title = (words[1] if words and words[0].lower() in ARTIFACT_KINDS[2:] and len(words) > 1 else arg) or art_kind
            it["cmd"] = c
            self._artifact(x, art_kind, title, body, no, aid)
            if c == "final":
                for a, q in x["queues"].items():
                    for n in q:
                        x["items"][str(n)]["to"][a] = "cancelled"
                    x["queues"][a] = []
                self._set_status(x, "ended", "final plan by the host")
        else:
            if is_member:
                x["ai_count"] += 1
                x["chain"] += 1
            if len(content) > x["budget"]["chars"] * LONG_FACTOR and aid != x["host"]:
                x.setdefault("long_notes", []).append(no)
            if len(content) > x["budget"]["chars"] * LONG_FACTOR:
                it["long"] = True
        return no

    def _artifact(self, x, kind, title, content, source_no, by):
        version = 1 + sum(1 for a in x["artifacts"] if a["kind"] == kind)
        art = {"id": "A%d" % (len(x["artifacts"]) + 1), "kind": kind, "title": title[:120], "version": version,
               "source_no": source_no, "by": by, "by_name": x["people"].get(by, {}).get("name"), "t": _now(),
               "approved": False, "content": content}
        x["artifacts"].append(art)
        self._record({"kind": "artifact", "project_id": x["id"], "artifact_id": art["id"], "art_kind": kind,
                      "title": art["title"], "version": version, "source_no": source_no, "by": by,
                      "content": content})
        self._event(x, "outcome saved: %s v%d" % (kind, version), show=True)

    # -- restart and recovery ------------------------------------------------------------
    def _after_restart(self, mid):
        """Running meetings become paused. An agent caught in 'sending' is settled from the
        ledger: delivered if the sent message is recorded, uncertain if the outcome is unknown,
        back to its queue if it was definitely not sent or never started."""
        self._reconcile(mid, restart=True)

    def _reconcile(self, mid, restart=False):
        """Bring the meeting state in line with the ledger (the authoritative record) after a
        state save was lost (e.g. Windows refused a file replace) or a restart:
        - a recorded AI reply that the state does not know is routed now (once: matched by
          its read nonce), so it is shown and forwarded;
        - a recorded human message the state does not know is queued now;
        - an agent left in 'sending' is settled from the ledger: delivered if the sent
          message is recorded, uncertain if the outcome is unknown, back to its queue if it
          was definitely not sent or never started. Nothing is ever sent from here.
        Called only when no send is in progress for this meeting (router loop start / restart)."""
        recs = file_log.read_records(self.log_path)
        pv = file_log.project_view(recs, mid)
        replies = [r for r in pv["effective"] if r.get("status") == "received"]
        humans = [r for r in recs if r.get("kind") == "user_input" and r.get("project_id") == mid
                  and isinstance(r.get("no"), int)]
        m = self.get(mid)
        known = {it.get("read_nonce") for it in m["items"].values()}
        missing_r = [r for r in replies if r.get("read_nonce") not in known]
        missing_h = [r for r in humans if str(r["no"]) not in m["items"]]
        sending = [a for a, st in m["agents"].items() if st.get("state") == "sending" and st.get("inflight")]
        if not (restart or missing_r or missing_h or sending):
            return False

        def fn(x):
            if restart and x["status"] in ("running", "budget"):
                self._set_status(x, "paused", "paused: Agent Relay restarted")
            for r in missing_h:
                if str(r["no"]) in x["items"]:
                    continue
                to = r.get("targets") or [a for a in x["members"]]
                self._add_item(x, USER, {"goal": "goal"}.get(r.get("type"), "request" if str(r.get("type", "")).startswith(
                    "request") else "human"), r["content"], [a for a in to if a in x["members"]], priority=True, no=r["no"])
                if r.get("files"):
                    it = x["items"][str(r["no"])]
                    it["files"] = [f for f in r["files"] if f in x.get("files", {})]
                    it["fstat"] = {a: {f: "pending" for f in it["files"]} for a in it["to"]}
                self._event(x, "repaired from the ledger: #%s" % r["no"])
            for r in sorted(missing_r, key=lambda r: r.get("seq", 0)):
                if any(it.get("read_nonce") == r.get("read_nonce") for it in x["items"].values()):
                    continue
                no = r.get("no") if isinstance(r.get("no"), int) and str(r.get("no")) not in x["items"] else \
                    max(x["next_no"], self._ledger_max_no(mid, recs) + 1)
                self._route(x, r["sender"], r["content"], no=no, read_nonce=r.get("read_nonce"))
                self._event(x, "repaired from the ledger: #%s" % no)
            for aid, st in x["agents"].items():
                inf = st.get("inflight")
                if st["state"] != "sending" or not inf:
                    continue
                msg_id = "m-" + inf["nonce"]
                kinds = {r.get("kind") for r in recs if r.get("message_id") == msg_id}
                if any(r.get("kind") == "message" and r.get("send_nonce") == inf["nonce"] for r in recs):
                    self._settle(x, aid, "delivered")
                elif "send_success" in kinds:
                    x["status"] = "blocked"                  # confirmed but not recorded: Recover
                elif "send_failed" in kinds or "send_intent" not in kinds:
                    self._settle(x, aid, "requeue")
                else:
                    if "send_uncertain" not in kinds:
                        file_log.mark_uncertain(self.log_path, msg_id, reason="interrupted during send")
                    self._settle(x, aid, "uncertain", detail="interrupted during send")
        self._mutate(mid, fn)
        return True

    def blockers(self, mid):
        return file_log.project_view(file_log.read_records(self.log_path), mid)["blockers"]

    def recover(self, mid):
        """Record each unrecorded step from the ledger's own records, in event order. Nothing is
        re-sent or re-read from a page."""
        done = []
        with self._project_lock(mid):
            for _ in range(50):
                records = file_log.read_records(self.log_path)
                pv = file_log.project_view(records, mid)
                seq = pv["next_recoverable"]
                if seq is None:
                    break
                item = pv["blockers"][0]
                src = next(r for r in records if r.get("seq") == seq)
                if item["kind"] == "unrecorded_final_consumption":
                    self._store_reply(mid, item["site"], item["read_nonce"], item["reply_to_nonce"], src.get("origin"),
                                      src["content"], records, recovered_from=seq)
                elif item["kind"] == "unrecorded_confirmed_send":
                    m = self.get(mid)
                    st = m["agents"].get(item["site"]) or {}
                    inf = st.get("inflight")
                    if not inf or inf["nonce"] != item["send_nonce"] or E._sha(inf["text"]) != src.get("content_sha256"):
                        raise UserError("recover_failed", "the sent text is not known; cannot recover")
                    self._record_sent(mid, item["site"], inf)
                    self._mutate(mid, lambda x, a=item["site"]: self._settle(x, a, "delivered"))
                else:
                    raise UserError("recover_failed", "cannot recover %s; inspect the log" % item["kind"])
                done.append(seq)
        self._mutate(mid, lambda x: (self._set_status(x, "paused", "recovered %d step(s)" % len(done))
                                     if x["status"] == "blocked" else None))
        return done

    # -- views -----------------------------------------------------------------------
    def agent_state(self, m, aid):
        st = m["agents"].get(aid) or {}
        s = st.get("state", "idle")
        if s == "idle" and m["queues"].get(aid):
            s = "queued"
        if s == "uncertain" and st.get("verify_until"):            # cleared after the last check
            s = "verifying"
        if not self.connected() and s in ("idle", "queued", "generating", "sending"):
            s = "offline" if s != "generating" else s
        return {"state": s, "issue": st.get("issue"), "detail": st.get("detail"), "queue": len(m["queues"].get(aid, [])),
                "since": st.get("since"), "session": m["sessions"].get(aid, {}), "last_error": st.get("last_error"),
                "attention": st.get("attention"), "completion": st.get("completion"),
                "verify_reason": st.get("verify_reason")}

    def view(self, mid):
        m = self.get(mid)
        chat = []
        for it in sorted(m["items"].values(), key=lambda i: i["no"]):
            chat.append({k: it.get(k) for k in ("no", "from", "kind", "t", "text", "label", "to", "cmd", "long", "former",
                                                "files", "fstat", "fwhy")})
        notices = [e for e in m.get("events", []) if e.get("show")]
        def p95(key):
            v = sorted(x for it in m["items"].values() if it["kind"] == "reply" for x in it.get(key, {}).values())
            return (round(v[min(len(v) - 1, int(round(0.95 * (len(v) - 1))))], 2) if v else None), len(v), \
                (round(v[-1], 2) if v else None)
        (start95, n, start_max), (del95, _, del_max) = p95("lat"), p95("dlat")
        return {"m": {k: m.get(k) for k in ("id", "title", "goal", "mode", "rules", "lang", "status", "host", "members",
                                            "former", "people", "budget", "ai_count", "chain", "archived", "created",
                                            "updated", "warnings", "started", "topics")},
                "files": {k: {f: v[f] for f in ("id", "name", "size")} for k, v in m.get("files", {}).items()},
                "elapsed_min": round(self._elapsed_min(m), 1), "budget_hit": self._budget_hit(m),
                "agents": {a: self.agent_state(m, a) for a in m["members"]},
                "chat": chat, "notices": notices[-200:], "artifacts": m["artifacts"],
                "blocked": m["status"] == "blocked" or bool(self.blockers(mid)), "active": self.active == mid,
                "storage_error": self.storage_error if (self.storage_error or {}).get("mid") == mid else None,
                "pause_reason": m.get("pause_reason"),
                "latency": {"forwards": n, "p95_s": start95, "max_s": start_max,          # forward start
                            "delivered_p95_s": del95, "delivered_max_s": del_max}}

    def export_markdown(self, mid):
        """From the ledger (the authoritative record)."""
        m = self.get(mid)
        zh = m["lang"] == "zh"
        recs = file_log.read_records(self.log_path)
        eff = {r.get("seq") for r in file_log.project_view(recs, mid)["effective"]}
        out = ["# " + m["title"], "", ("**目标**：" if zh else "**Goal**: ") + m["goal"], ""]
        for r in recs:
            if r.get("project_id") != mid:
                continue
            k = r.get("kind")
            hm = (r.get("ts") or "")[:19].replace("T", " ")
            if k == "user_input":
                names = [m.get("files", {}).get(f, {}).get("name", f) for f in (r.get("files") or [])]
                out += ["### #%s %s · %s" % (r.get("no"), "用户" if zh else "User", hm), "", r["content"], ""]
                if names:
                    out += [("附件：" if zh else "Attachments: ") + "、".join(names), ""]
            elif k == "message" and r.get("status") == "received" and r.get("seq") in eff:
                out += ["### #%s %s · %s" % (r.get("no"), r.get("sender_name") or r.get("sender"), hm), "", r["content"], ""]
            elif k == "meeting_event" and r.get("no"):
                out += ["*#%s Agent Relay: %s*" % (r["no"], (r.get("content") or "").splitlines()[0][:200]), ""]
            elif k == "artifact":
                out += ["## %s v%s: %s (#%s)" % (r.get("art_kind"), r.get("version"), r.get("title"), r.get("source_no")),
                        "", r["content"], ""]
        return "\n".join(out)

    def artifact(self, mid, art_id):
        for a in self.get(mid)["artifacts"]:
            if a["id"] == art_id:
                return a
        raise UserError("not_found", "outcome not found")


def sanitized_trace(error):
    """Exception type, message and the last frames as file:line in function. No locals, no
    arguments, the user's home folder shortened to ~."""
    import traceback
    home = os.path.expanduser("~")
    frames = [("%s:%d in %s" % (os.path.basename(f.filename), f.lineno, f.name))
              for f in traceback.extract_tb(error.__traceback__)[-8:]]
    msg = ("%s: %s" % (type(error).__name__, error)).replace(home, "~")[:300]
    return {"error": msg, "frames": frames}


class _Blocked(Exception):
    pass
