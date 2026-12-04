#!/usr/bin/env python3
"""Agent Relay Skill v1.0.0-rc4 — Native Messaging host (native_host.py).

条件 2（ChatGPT 验收条件）：扩展与协调器是两个不同的运行时；只写
出两边是不够的，必须有一条**可运行的连接**。本文件就是这条连接的
本机一端：Chrome Native Messaging host。

RC3 Correction 1：Chrome 的 host 清单 `path` 必须指向一个 .exe，
不能指向 .bat 或 .py。所以 Chrome 拉起的是
transport/agent-relay-host.exe（C 启动器，见
transport/native_host/），启动器再拉起本文件（python.exe
native_host.py）。本文件本身的逻辑没变；它不知道自己是被谁拉起的。

两条通道：
1. 扩展 ↔ 本 host：Chrome Native Messaging 协议——stdin/stdout 上的
   4 字节小端长度前缀 + UTF-8 JSON（Chrome 的标准格式）。
   Chrome 在扩展连接 native host 时拉起 agent-relay-host.exe；
   端口关闭（stdin 到 EOF）时本进程干净退出；下次连接再拉起。
2. 本 host ↔ orchestrator/run.py：本机文件队列（state 目录下）：
   - inbox.jsonl：run.py 写命令（send / read_latest / health / ping）。
   - outbox.jsonl：本 host 写结果（扩展回来的回复、发送结果、错误）。
   - 两个文件都是追加日志（审计用），本 host 用偏移文件记录已处理
     到 inbox 的第几行；重启后从偏移处继续，不丢、不重复。
   这样 run.py 与扩展之间不需要 socket；文件日志就是接口（带发送
   事务语义，见 orchestrator/file_log.py）。

认证（本地纵深防御）：run.py 首次运行时在 state 目录下生成一个
0600 权限的 secret 文件；写进 inbox 的每条命令必须带上这个 secret
（字段 "auth"）。本 host 逐条核对，secret 不对的命令直接丢弃并记
一条审计记录。注意：这防的是本机上别的进程冒充 run.py 写命令；
它不能代替用户审批（审批只认本地审批页；Muse 审批卡在 RC4 里只是通知/展示通道，不能授权执行）。

本 host 的权限边界：
- 只读写自己的 state 目录（inbox/outbox/offset/secret/heartbeat）。
- 不读任意文件，不执行系统命令，不释放审批。
- 从扩展收到的内容只当数据转发进 outbox，绝不执行。

用法：
    python3 native_host.py --state-dir /path/to/state/native_host
    # Chrome 用 Native Messaging 清单（transport/extension/
    # com.agentrelay.host.json）拉起本进程；stdin/stdout 走扩展通道。

测试：tests/test_native_host.py 用脚本模拟扩展那一端——拉起本进程，
发一条消息进 stdin，读回 stdout 的回复，并验证 inbox→扩展→outbox
的整条往返（见 tests/TEST-RECORDS-v2.md）。
RC15 Candidate 5（P0-C，事务防重放）：
- 只接受“本进程派发过”的请求的结果（内存请求表 + 每进程随机 generation）。
  重启后的 host 请求表为空：旧进程派发的任何请求都是终态，历史 inbox/outbox
  只做审计，永远不能让一个结果被接受。
- 每个结果按协议只消费一次：send 有一个 send_result 和一个 reply_complete
  （两个独立事件）；其它命令各一个结果。消费在写 outbox 之前、在锁内标记。
- 派发前先持久化：send 先写无内容的 dispatch.jsonl 日志，再 fsync 偏移，
  然后才转发。崩溃只会“丢掉”一条命令（适配器得到 UNCERTAIN，不自动重发），
  不会把同一条命令派发两次。偏移不可读时，积压中的 send 一律拒绝为
  dispatch_state_unknown。命令带 issued_at，超过 30 秒的拒绝为 command_expired。
- 拒绝记录只有原因码，不含内容；扩展结果的拒绝记录不带 nonce 字段。
RC15 Candidate 6:同一个 state 目录只允许一个 Host 派发(操作系统锁,在读取任何状态之前取得);
派发历史一旦不可信即写入 dispatch.quarantine.json 永久隔离(先隔离、后修复);
send 先查历史再查过期;带正文的结果必须带与命令相同的 session_id。
"""

import argparse
import json
import os
import secrets as _secrets
import struct
import sys
import threading
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "orchestrator"))
from locking import FileLock  # noqa: E402

POLL_SECONDS = 0.5
HEARTBEAT_SECONDS = 30

# RC15 candidate 4 (P0-B), receive boundary: the extension may only answer
# commands this host forwarded. Each result type must carry the nonce of a
# forwarded command of the matching type; reply_complete must carry the nonce
# of a forwarded SEND. Anything else is unsolicited: it is NOT written to the
# outbox (its content never reaches run.py); only a content-free audit line
# (type and reason) is recorded. Content-free control envelopes are allowed.
RESULT_FOR = {
    "pong": ("ping",),
    "health_result": ("health",),
    "read_result": ("read_latest",),
    "send_result": ("send",),
    "collect_dom_result": ("collect_dom",),
    "last_sent_result": ("last_sent",),
    "read_latest_result": ("read_latest",),
    "reply_complete": ("send",),
    "unknown_command_result": (),
}
CONTENT_FREE_TYPES = {"authorization_event", "e2e_browser_ready", "e2e_readonly_stage",
                      "shutdown"}
CONTENT_FREE_FIELDS = ("type", "site", "event", "reason", "run_id", "extension_id",
                       "probe_nonce", "stage", "operation", "time_ms", "readiness")

# RC15 candidate 5 (P0-C): transaction consumption. A result is accepted only
# for a request THIS host process dispatched (the in-memory request table; a
# restarted host starts empty, so nothing from an earlier process can ever be
# accepted), and only as many times as the protocol allows:
#   send        -> one send_result AND one reply_complete (two separate events)
#   read_latest -> one result (read_result or read_latest_result)
#   every other -> one result
# The inbox and outbox are audit logs only; they never make a result acceptable.
CONSUMPTION_SLOTS = {"send_result": "result", "read_result": "result",
                     "read_latest_result": "result", "health_result": "result",
                     "collect_dom_result": "result", "last_sent_result": "result",
                     "pong": "result", "reply_complete": "completion"}
PAGE_COMMANDS = ("send", "read_latest", "health", "last_sent", "collect_dom")
# Commands older than this (by the adapter's issued_at) are refused before
# dispatch: a backlog left behind by a crash or a stopped host is never replayed.
COMMAND_TTL_SECONDS = 30
CLOCK_SKEW_SECONDS = 5
# How long a dispatched request may still be answered.
RESULT_TTL_SECONDS = {"send": 30 * 60, "read_latest": 120, "health": 120,
                      "collect_dom": 120, "last_sent": 120, "ping": 120}
COMPLETION_TTL_SECONDS = 30 * 60
MAX_REQUESTS = 2000
# Candidate 6 proposal (review B): one host per state directory. A second host
# (another Chrome profile, or a reconnect while the old process is still exiting)
# waits this long for the OS lock, then exits without dispatching anything.
HOST_LOCK_WAIT_SECONDS = 10


def _utcnow():
    return datetime.now(timezone.utc).isoformat()


def read_message(stream):
    """Read one length-prefixed JSON message from a binary stream.

    Returns the decoded object, or None on EOF.
    """
    header = stream.read(4)
    if not header:
        return None
    if len(header) < 4:
        raise ValueError("truncated native message header")
    (length,) = struct.unpack("<I", header)
    if length > 10 * 1024 * 1024:
        raise ValueError(f"native message too large: {length} bytes")
    raw = stream.read(length)
    if len(raw) < length:
        raise ValueError("truncated native message body")
    return json.loads(raw.decode("utf-8"))


def write_message(stream, obj):
    """Write one length-prefixed JSON message to a binary stream."""
    raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    stream.write(struct.pack("<I", len(raw)))
    stream.write(raw)
    stream.flush()


def _load_secret(state_dir):
    """Read (or create) the local shared secret, mode 0600."""
    path = os.path.join(state_dir, "secret")
    if os.path.exists(path):
        with open(path, "r", encoding="ascii") as f:
            return f.read().strip()
    value = _secrets.token_hex(32)
    os.makedirs(state_dir, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_WRONLY, 0o600)
    try:
        os.write(fd, value.encode("ascii"))
    finally:
        os.close(fd)
    return value


def _fsync_dir(path):
    if os.name == "nt":
        return  # directory fsync is not available on Windows; os.replace is atomic
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


class NativeHost:
    """Chrome Native Messaging host + file-queue bridge to run.py."""

    def __init__(self, state_dir, stdin=None, stdout=None):
        self.state_dir = state_dir
        self.inbox = os.path.join(state_dir, "inbox.jsonl")
        self.outbox = os.path.join(state_dir, "outbox.jsonl")
        self.offset_file = os.path.join(state_dir, "inbox.offset")
        self.journal = os.path.join(state_dir, "dispatch.jsonl")
        self.quarantine_file = os.path.join(state_dir, "dispatch.quarantine.json")
        self.heartbeat_file = os.path.join(state_dir, "heartbeat.json")
        self.secret = _load_secret(state_dir)
        self.stdin = stdin or sys.stdin.buffer
        self.stdout = stdout or sys.stdout.buffer
        self._stop = threading.Event()
        self._last_heartbeat = 0.0
        # A fresh token per process: requests of an earlier process are
        # terminal (never accepted), whatever the files say.
        self.generation = _secrets.token_hex(8)
        # nonce -> request record of every command THIS process dispatched.
        self._requests = {}
        self._lock = threading.Lock()
        self._offset, self._backlog_end = self._load_offset()
        self._started_at = time.time()
        (self._journal_nonces, self._journal_ok, problems, journal_max_line,
         repair) = self._load_journal()
        if journal_max_line is not None and journal_max_line >= self._offset:
            problems.append("offset_behind_journal")
        # Candidate 6 (C): once the dispatch history cannot be trusted (corrupt
        # or incomplete record, lost journal, offset behind a journalled
        # dispatch, truncated tail), that loss of trust is PERSISTED in
        # dispatch.quarantine.json BEFORE anything is repaired, and it is never
        # lifted automatically: every inbox line before the recorded line and
        # every send issued before the recorded time stays "may have been
        # dispatched" for ever (dispatch_state_unknown, UNCERTAIN, never sent).
        # A restart, a new journal or a repaired tail does not make the old
        # history trustworthy again.
        q = self._load_quarantine()
        lines_now = len(self._complete_inbox_lines())
        if problems:
            q = {"untrusted_before_line": max(q["untrusted_before_line"] if q else 0, lines_now),
                 "untrusted_issued_before": max(q["untrusted_issued_before"] if q else 0, self._started_at),
                 "reasons": sorted(set((q["reasons"] if q else []) + problems))}
            self._write_quarantine(q)
            self._append_outbox({"direction": "host_error", "error": "dispatch_state_suspect",
                                 "reasons": q["reasons"]})
        repair()
        self._quarantine = q

    # -- durable dispatch state ------------------------------------------------

    def _complete_inbox_lines(self):
        """Complete (newline-terminated) inbox lines; a trailing partial line
        is still being written and is not counted."""
        try:
            with open(self.inbox, "rb") as f:
                raw = f.read()
        except FileNotFoundError:
            return []
        parts = raw.split(b"\n")
        parts.pop()
        return parts

    def _load_offset(self):
        """(offset, backlog_end). backlog_end > 0 means the offset is unknown:
        the first backlog_end lines may or may not have been dispatched by an
        earlier process, so no send among them may be dispatched now."""
        lines = len(self._complete_inbox_lines())
        try:
            with open(self.offset_file, "r", encoding="ascii") as f:
                text = f.read().strip()
            value = int(text)
            if value < 0 or value > lines:
                raise ValueError("offset out of range")
            return value, 0
        except FileNotFoundError:
            if lines == 0:
                return 0, 0
        except (OSError, ValueError):
            pass
        return 0, lines

    def _load_journal(self):
        """(send nonces ever dispatched, readable, problems, max journalled line, repair).

        Nothing is changed on disk here; `repair` (run only after a loss of trust
        has been persisted) cuts off a partial last line or creates the journal.
        The journal is created at every start, so a missing journal next to a
        non-empty inbox means it was lost. Every record must be complete:
        journal_created {event, ts}; dispatch_intent {event, nonce, type, line}.
        A record that is not valid JSON or lacks a field is never skipped
        silently: the history is then untrusted."""
        out, problems, max_line = set(), [], None
        noop = (lambda: None)
        try:
            with open(self.journal, "rb") as f:
                raw = f.read()
        except FileNotFoundError:
            if self._complete_inbox_lines():
                problems.append("journal_missing")
            return out, True, problems, None, self._create_journal
        except OSError:
            return out, False, ["journal_unreadable"], None, noop
        repair = noop
        if raw and not raw.endswith(b"\n"):
            keep = raw.rfind(b"\n") + 1
            problems.append("journal_tail_truncated")
            raw = raw[:keep]

            def repair():
                with open(self.journal, "r+b") as f:
                    f.truncate(keep)
                    f.flush()
                    os.fsync(f.fileno())
        for line in raw.split(b"\n")[:-1]:
            try:
                rec = json.loads(line.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                rec = None
            if isinstance(rec, dict) and rec.get("event") == "journal_created" and rec.get("ts"):
                continue
            if not (isinstance(rec, dict) and rec.get("event") == "dispatch_intent" and
                    isinstance(rec.get("nonce"), str) and rec.get("nonce") and
                    isinstance(rec.get("type"), str) and isinstance(rec.get("line"), int) and
                    not isinstance(rec.get("line"), bool)):
                problems.append("journal_corrupt_record")
                if isinstance(rec, dict) and isinstance(rec.get("nonce"), str):
                    out.add(rec["nonce"])      # still history, even if incomplete
                continue
            out.add(rec["nonce"])
            max_line = rec["line"] if max_line is None else max(max_line, rec["line"])
        return out, True, problems, max_line, repair

    def _create_journal(self):
        with open(self.journal, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": _utcnow(), "event": "journal_created",
                                "host_generation": self.generation}) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def _load_quarantine(self):
        try:
            with open(self.quarantine_file, "r", encoding="utf-8") as f:
                q = json.load(f)
            if not (isinstance(q, dict) and isinstance(q.get("untrusted_before_line"), int) and
                    isinstance(q.get("untrusted_issued_before"), (int, float)) and
                    isinstance(q.get("reasons"), list)):
                raise ValueError("bad quarantine record")
            return q
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            # An unreadable quarantine is itself a loss of trust: everything now
            # present stays untrusted (rewritten by the caller).
            return {"untrusted_before_line": len(self._complete_inbox_lines()),
                    "untrusted_issued_before": time.time(), "reasons": ["quarantine_unreadable"]}

    def _write_quarantine(self, q):
        tmp = self.quarantine_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dict(q, ts=_utcnow()), f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.quarantine_file)
        _fsync_dir(self.state_dir)

    def _write_offset(self, value):
        tmp = self.offset_file + ".tmp"
        with open(tmp, "w", encoding="ascii") as f:
            f.write(str(value))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.offset_file)
        _fsync_dir(self.state_dir)

    def _journal_dispatch(self, nonce, ctype, index):
        rec = {"ts": _utcnow(), "event": "dispatch_intent", "nonce": nonce,
               "type": ctype, "line": index, "host_generation": self.generation}
        with open(self.journal, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
            f.flush()
            os.fsync(f.fileno())
        self._journal_nonces.add(nonce)

    # -- receive boundary -------------------------------------------------------

    def _register(self, cmd):
        nonce = cmd.get("nonce")
        if not isinstance(nonce, str) or not nonce:
            return
        ctype = cmd.get("type")
        now = time.time()
        req = {"type": ctype, "site": cmd.get("site"),
               "session_id": cmd.get("session_id") if isinstance(cmd.get("session_id"), str) else None,
               "generation": self.generation, "dispatched_at": now,
               "state": "dispatched", "consumed": set(), "cancelled": set()}
        if ctype != "send":
            req["consumed"].add("completion")
        with self._lock:
            if len(self._requests) >= MAX_REQUESTS:
                oldest = sorted(self._requests, key=lambda n: self._requests[n]["dispatched_at"])
                for n in oldest[:len(self._requests) - MAX_REQUESTS + 1]:
                    del self._requests[n]
            self._requests[nonce] = req

    def _cancel_site(self, site, why):
        """The user revoked/paused/stopped (or a newer grant replaced) the chat
        of this site: nothing that was still pending for it may bring page
        data in. A send's own send_result is still accepted (it is the only
        evidence of whether the click happened)."""
        with self._lock:
            for req in self._requests.values():
                if site is not None and req.get("site") != site:
                    continue
                if req["type"] == "send":
                    req["cancelled"].add("completion")
                else:
                    req["cancelled"].add("result")

    def consume(self, msg):
        """Atomically decide whether this envelope may be accepted, and mark
        it consumed in the same step. (True, None) or (False, reason_code)."""
        mtype = msg.get("type")
        if mtype in CONTENT_FREE_TYPES:
            if mtype == "authorization_event" and msg.get("event") in ("revoked", "paused"):
                self._cancel_site(msg.get("site") if msg.get("event") == "revoked" else None,
                                  msg.get("event"))
            return True, None
        allowed = RESULT_FOR.get(mtype)
        if allowed is None:
            return False, "unexpected_type"
        nonce = msg.get("nonce")
        if not isinstance(nonce, str) or not nonce:
            return False, "no_forwarded_command"
        slot = CONSUMPTION_SLOTS.get(mtype)
        with self._lock:
            req = self._requests.get(nonce)
            if req is None:
                return False, "no_forwarded_command"
            if req["type"] not in allowed:
                return False, "type_mismatch"
            if slot in req["consumed"]:
                return False, "already_consumed"
            age = time.time() - req["dispatched_at"]
            ttl = COMPLETION_TTL_SECONDS if slot == "completion" else \
                RESULT_TTL_SECONDS.get(req["type"], 120)
            if age > ttl:
                return False, "request_expired"
            sid = msg.get("session_id")
            carries_page_data = "content" in msg or msg.get("found") is True or \
                slot == "completion"
            # Review D: page data must carry exactly the command's session; a
            # missing session_id is a mismatch. Content-free errors may omit it.
            if req["session_id"] and (sid != req["session_id"] if carries_page_data
                                      else (sid is not None and sid != req["session_id"])):
                return False, "session_mismatch"
            if slot in req["cancelled"]:
                carries_page_data = "content" in msg or msg.get("found") is True or \
                    slot == "completion"
                if carries_page_data:
                    return False, "request_cancelled"
            req["consumed"].add(slot)
            if mtype == "send_result" and msg.get("delivery") == "not_sent":
                # Never clicked: there is no reply to complete.
                req["consumed"].add("completion")
            if req["consumed"] >= {"result", "completion"}:
                req["state"] = "consumed"
        return True, None

    # Candidate 4 name kept for callers/tests: a check only, no consumption.
    def solicited(self, msg):
        mtype = msg.get("type")
        if mtype in CONTENT_FREE_TYPES:
            return True, None
        allowed = RESULT_FOR.get(mtype)
        if allowed is None:
            return False, "unexpected_type"
        nonce = msg.get("nonce")
        with self._lock:
            req = self._requests.get(nonce) if isinstance(nonce, str) else None
        if req is None:
            return False, "no_forwarded_command"
        if req["type"] not in allowed:
            return False, "type_mismatch"
        return True, None

    # -- file helpers ------------------------------------------------------

    def _append_outbox(self, record):
        record = dict(record)
        record.setdefault("ts", _utcnow())
        with FileLock(self.outbox + ".lock", timeout=10):
            with open(self.outbox, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())

    def _write_heartbeat(self):
        now = time.time()
        if now - self._last_heartbeat < HEARTBEAT_SECONDS:
            return
        self._last_heartbeat = now
        tmp = self.heartbeat_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "last_update": _utcnow(),
                       "status": "running"}, f)
        os.replace(tmp, self.heartbeat_file)

    def _reject(self, reason, mtype):
        # Content-free: a reason code and the envelope type only. No nonce
        # field (the adapter matches records by nonce), no page data.
        self._append_outbox({"direction": "host_error",
                             "error": "unsolicited_envelope_dropped",
                             "reason": reason,
                             "envelope_type": str(mtype)[:40]})

    # -- extension channel (stdin/stdout) -----------------------------------

    def _stdin_reader(self):
        """Thread: read envelopes from the extension, append to outbox."""
        try:
            while not self._stop.is_set():
                try:
                    msg = read_message(self.stdin)
                except (ValueError, OSError):
                    break
                if msg is None:  # EOF: Chrome closed the port.
                    break
                if not isinstance(msg, dict):
                    continue
                self._accept(msg)
                if msg.get("type") == "shutdown":
                    self._stop.set()
                    break
        finally:
            self._stop.set()

    def _accept(self, msg):
        # Consumption is decided and recorded BEFORE the body is written: a
        # crash after this point loses at most this one record (the adapter
        # then reports UNCERTAIN); it can never write a result twice.
        ok, reason = self.consume(msg)
        if not ok:
            self._reject(reason, msg.get("type"))
            return False
        if msg.get("type") in CONTENT_FREE_TYPES:
            msg = {k: msg[k] for k in CONTENT_FREE_FIELDS if k in msg}
        self._append_outbox({"direction": "extension_to_coordinator",
                             "envelope": msg})
        return True

    def _send_to_extension(self, obj):
        try:
            write_message(self.stdout, obj)
            return True
        except (BrokenPipeError, OSError):
            # Extension disconnected; the command cannot be delivered.
            return False

    # -- coordinator queue (inbox file) ---------------------------------------

    def _poll_inbox(self):
        lines = self._complete_inbox_lines()
        while self._offset < len(lines) and not self._stop.is_set():
            index = self._offset
            raw = lines[index].strip()
            in_backlog = index < self._backlog_end
            if not raw:
                self._offset += 1
                self._write_offset(self._offset)
                continue
            try:
                cmd = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                cmd = None
            if not isinstance(cmd, dict):
                self._offset += 1
                self._write_offset(self._offset)
                self._append_outbox({"direction": "host_error",
                                     "error": "bad_inbox_json",
                                     "line_number": index + 1})
                continue
            self._handle_command(cmd, index, in_backlog)

    def _refuse(self, cmd, error, with_nonce=True):
        rec = {"direction": "host_error", "error": error,
               "command_id": cmd.get("id"), "type": cmd.get("type")}
        if with_nonce and isinstance(cmd.get("nonce"), str):
            rec["nonce"] = cmd.get("nonce")
        self._append_outbox(rec)

    def _untrusted(self, index, issued):
        q = self._quarantine
        if not q:
            return False
        if index < q["untrusted_before_line"]:
            return True
        return not isinstance(issued, (int, float)) or issued < q["untrusted_issued_before"]

    def _dispatch_check(self, cmd, in_backlog, index=0):
        """None if the command may be dispatched now, else (error, with_nonce)."""
        ctype = cmd.get("type")
        nonce = cmd.get("nonce")
        if ctype not in PAGE_COMMANDS and ctype != "ping":
            return None
        if not isinstance(nonce, str) or not nonce:
            return "missing_nonce", False
        if ctype == "send" and nonce in self._journal_nonces:
            # Review C: history first. A send already dispatched (by any process)
            # is refused WITHOUT a nonce field, so no later "definitely not sent"
            # record (command_expired) can be mistaken for its outcome.
            return "duplicate_send_nonce", False
        if ctype == "send" and (in_backlog or self._untrusted(index, cmd.get("issued_at"))):
            # The offset or the dispatch history was lost: this send may have been
            # dispatched by an earlier process. Never dispatched again; UNCERTAIN.
            return "dispatch_state_unknown", True
        issued = cmd.get("issued_at")
        if ctype != "ping" or issued is not None:
            if not isinstance(issued, (int, float)) or isinstance(issued, bool):
                return "missing_issued_at", True
            now = time.time()
            if now - issued > COMMAND_TTL_SECONDS or issued - now > CLOCK_SKEW_SECONDS:
                if in_backlog:
                    return "dispatch_state_unknown", True
                return "command_expired", True
        if in_backlog:
            return "dispatch_state_unknown", True
        if ctype == "send":
            if not self._journal_ok:
                return "dispatch_state_unknown", True

        with self._lock:
            if nonce in self._requests:
                return "duplicate_nonce", False
        return None

    def _handle_command(self, cmd, index, in_backlog):
        cmd_id = cmd.get("id")
        if cmd.get("auth") != self.secret:
            self._offset = index + 1
            self._write_offset(self._offset)
            self._append_outbox({"direction": "host_error",
                                 "error": "bad_auth",
                                 "command_id": cmd_id})
            return
        ctype = cmd.get("type")
        refused = self._dispatch_check(cmd, in_backlog, index)
        if refused is not None:
            self._offset = index + 1
            self._write_offset(self._offset)
            self._refuse(cmd, refused[0], with_nonce=refused[1])
            return
        if ctype not in PAGE_COMMANDS and ctype != "ping":
            self._offset = index + 1
            self._write_offset(self._offset)
            self._append_outbox({"direction": "host_error",
                                 "error": "unknown_command_type:" + str(ctype)[:40],
                                 "command_id": cmd_id})
            return
        nonce = cmd.get("nonce")
        # Dispatch intent is durable BEFORE the command leaves this process:
        # (1) a send is journalled, (2) the offset moves past this line. A
        # crash after this point can lose the command (never dispatched ->
        # the adapter times out, UNCERTAIN, no automatic resend) but can
        # never dispatch it twice.
        if ctype == "send":
            try:
                self._journal_dispatch(nonce, ctype, index)
            except OSError:
                self._offset = index + 1
                self._write_offset(self._offset)
                self._refuse(cmd, "dispatch_state_unknown")
                return
        self._offset = index + 1
        self._write_offset(self._offset)
        self._register(cmd)
        if ctype == "ping":
            envelope = {"type": "ping", "nonce": nonce}
        else:
            envelope = dict(cmd)
            envelope.pop("auth", None)
        if not self._send_to_extension(envelope):
            self._append_outbox({"direction": "host_error",
                                 "error": "extension_not_connected",
                                 "command_id": cmd_id,
                                 "nonce": nonce,
                                 "type": ctype})

    # -- main loop ------------------------------------------------------------

    def run(self):
        reader = threading.Thread(target=self._stdin_reader, daemon=True)
        reader.start()
        try:
            while not self._stop.is_set():
                self._write_heartbeat()
                self._poll_inbox()
                # Wait briefly; interrupted promptly by _stop via timeout.
                self._stop.wait(POLL_SECONDS)
        finally:
            self._stop.set()
            reader.join(timeout=2)
        return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Agent Relay native messaging host")
    parser.add_argument("--state-dir", required=True,
                        help="directory holding inbox.jsonl / outbox.jsonl")
    args = parser.parse_args(argv)
    os.makedirs(args.state_dir, exist_ok=True)
    # Review B: the OS lock is held for the life of the process and released by
    # the OS when it exits or dies; state is loaded only after it is held.
    lock = FileLock(os.path.join(args.state_dir, "host.lock"), timeout=HOST_LOCK_WAIT_SECONDS)
    try:
        lock.__enter__()
    except TimeoutError:
        with FileLock(os.path.join(args.state_dir, "outbox.jsonl.lock"), timeout=10):
            with open(os.path.join(args.state_dir, "outbox.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps({"direction": "host_error", "error": "host_busy",
                                    "ts": _utcnow()}) + "\n")
                f.flush()
                os.fsync(f.fileno())
        return 3
    try:
        host = NativeHost(args.state_dir)
        return host.run()
    finally:
        lock.__exit__(None, None, None)


if __name__ == "__main__":
    sys.exit(main())
