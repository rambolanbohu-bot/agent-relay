#!/usr/bin/env python3
"""Agent Relay Skill v1.0.0-rc2 — 单写入者文件日志（v1 默认权威状态来源）.

RC2 改动（ChatGPT 审查 P1-3、Security-1）：
- 严格去重：message_id 在 kind="message" 的记录里唯一；nonce 在所有
  带 nonce 的记录里唯一。重复写入直接拒绝（退出码 1），绝不写两遍。
- 发送事务：发消息分三步写盘——先写 send_intent（想发），发完写
  send_success（已发）或 send_failed（没发出去）。绝不在“不知道
  发没发出去”的状态下猜。
- 重启对账（reconcile）：对账时对每个“有 intent、无结果”的 message_id
  去接收方核实：确认已收到 → 补 send_success；确认未收到 →
  补 send_failed（可重试）；核实不了 → 标记 send_uncertain（UNCERTAIN）
  并停下，绝不自动重发（条件 4：保守恢复）。
- 锁：改用 orchestrator/locking.py 的操作系统锁。RC1 的“锁文件超过
  60 秒就删掉”已删除——删锁可能删掉一个活着的写入者的锁（Security-1）。
  锁文件永不删除；进程死掉时操作系统自动释放锁。

为什么先用文件日志而不是 SQLite：
  云电脑 SQLite 只有在文件持久化、重启恢复、并发写入三项验证通过后，
  才能成为权威来源；验证未通过之前，权威来源是这份单写入者 JSONL 日志。
  （见 docs/KNOWN-LIMITATIONS.md）

规则：
- 只追加，不修改、不删除已写记录。旧记录永远保留（审计用）。
- 同一时间只有一个写入者：用操作系统排他锁保护；拿不到锁时等待重试，
  超时则报错退出，绝不两个写入者同时写。
- 每条记录带 seq（单调递增）、UTC 时间戳；含 content 的记录带
  content_sha256 与 content_len；content 超过 8000 字拒绝写入。
- 每次追加后 fsync，保证落盘。
- 本脚本只做状态记录，不推理、不发消息、不执行任何讨论内容。

用法：
    python3 file_log.py append --log state/discussion.jsonl \
        --record-file /path/to/record.json
    python3 file_log.py send-intent --log state/discussion.jsonl \
        --project-id P-001 --message-id m-001 --nonce n-001 \
        --content-hash <sha256> --content-len 123
    python3 file_log.py send-confirm --log state/discussion.jsonl \
        --message-id m-001 --outcome sent|failed
    python3 file_log.py mark-uncertain --log state/discussion.jsonl \
        --message-id m-001 --reason "receiver unreachable"
    python3 file_log.py reconcile --log state/discussion.jsonl \
        [--verify-cmd "python3 verify.py {message_id}"]
    python3 file_log.py uncertain --log state/discussion.jsonl
    python3 file_log.py last --log state/discussion.jsonl
    python3 file_log.py verify --log state/discussion.jsonl
    python3 file_log.py count --log state/discussion.jsonl

record.json 示例：
    {"project_id": "P-001", "kind": "message", "message_id": "m-001",
     "nonce": "n-001", "sender": "muse", "turn_number": 1,
     "content": "...", "status": "sent"}
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone

# locking.py lives next to this file.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from locking import FileLock, lock_path_for  # noqa: E402

MAX_CONTENT_CHARS = 8000
LOCK_TIMEOUT_SECONDS = 10


def _utcnow():
    return datetime.now(timezone.utc).isoformat()


def _content_hash(content):
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def read_records(log_path):
    records = []
    try:
        with open(log_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                records.append(json.loads(line))
    except FileNotFoundError:
        return []
    return records


def _check_dedup(records, record):
    """Strict dedup (P1-3). Raises ValueError on a duplicate.

    - message_id is unique among kind="message" records.
    - nonce is unique among all records that carry one.
    - a send_intent for a message_id is allowed only once; a send_success /
      send_failed / send_uncertain for a message_id is allowed only once and
      only after a send_intent for it.
    """
    kind = record.get("kind", "message")
    mid = record.get("message_id")
    nonce = record.get("nonce")
    for rec in records:
        if nonce is not None and rec.get("nonce") == nonce:
            raise ValueError(
                f"duplicate nonce: {nonce!r} (already in seq {rec.get('seq')})")
        if kind == "message" and rec.get("kind") == "message" \
                and mid is not None and rec.get("message_id") == mid:
            raise ValueError(
                f"duplicate message_id: {mid!r} "
                f"(already in seq {rec.get('seq')})")
    if kind == "send_intent":
        for rec in records:
            if rec.get("kind") == "send_intent" \
                    and rec.get("message_id") == mid:
                raise ValueError(
                    f"duplicate send_intent for message_id: {mid!r}")
    if kind in ("send_success", "send_failed", "send_uncertain"):
        intents = [r for r in records
                   if r.get("kind") == "send_intent"
                   and r.get("message_id") == mid]
        if not intents:
            raise ValueError(
                f"cannot record {kind} for {mid!r}: no send_intent on file")
        for rec in records:
            if rec.get("kind") in ("send_success", "send_failed",
                                   "send_uncertain") \
                    and rec.get("message_id") == mid:
                raise ValueError(
                    f"send outcome for {mid!r} already recorded "
                    f"(seq {rec.get('seq')}, kind {rec.get('kind')})")
    if kind == "send_reconciled":
        # HOTFIX 5 (P2, ATTEMPT-08): a late receipt may upgrade an
        # UNCERTAIN transaction to delivered-late (or failed) AFTER
        # the outcome was already recorded. The one-outcome rule
        # above forbids a second send_success / send_failed /
        # send_uncertain for the same message_id, so the upgrade
        # is recorded as a separate kind. It is allowed ONLY after
        # a send_uncertain (never after a terminal send_success /
        # send_failed — those are final), and only once per
        # message_id. This keeps the audit trail complete (the
        # original uncertain outcome stands as history) while
        # making the reconciliation itself durable and queryable.
        intents = [r for r in records
                   if r.get("kind") == "send_intent"
                   and r.get("message_id") == mid]
        if not intents:
            raise ValueError(
                f"cannot record send_reconciled for {mid!r}: "
                "no send_intent on file")
        uncertain = [r for r in records
                     if r.get("kind") == "send_uncertain"
                     and r.get("message_id") == mid]
        if not uncertain:
            raise ValueError(
                f"cannot record send_reconciled for {mid!r}: "
                "no send_uncertain on file (only an UNCERTAIN "
                "transaction can be reconciled)")
        for rec in records:
            if rec.get("kind") == "send_reconciled" \
                    and rec.get("message_id") == mid:
                raise ValueError(
                    f"send_reconciled for {mid!r} already recorded "
                    f"(seq {rec.get('seq')})")


def append_record(log_path, record):
    """Append one record (dedup-checked, locked, fsynced)."""
    if not isinstance(record, dict):
        raise ValueError("record must be a JSON object")
    content = record.get("content")
    if content is not None:
        if not isinstance(content, str):
            raise ValueError("content must be a string")
        if len(content) > MAX_CONTENT_CHARS:
            raise ValueError(
                f"content too long: {len(content)} chars, max {MAX_CONTENT_CHARS}")
        record["content_sha256"] = _content_hash(content)
        record["content_len"] = len(content)
    os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
    with FileLock(lock_path_for(log_path), timeout=LOCK_TIMEOUT_SECONDS):
        records = read_records(log_path)
        _check_dedup(records, record)
        record["seq"] = (records[-1]["seq"] + 1) if records else 1
        record["ts"] = _utcnow()
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
    return record


def send_intent(log_path, project_id, message_id, nonce,
                content_hash=None, content_len=None, extra=None):
    """Step 1 of the send transaction: record the intent BEFORE sending.

    ``extra`` (RC15 executors) adds fields to the SAME record, so they are
    written atomically with the intent; it can never override a core field."""
    if not message_id or not nonce:
        raise ValueError("send_intent requires message_id and nonce")
    record = {
        "kind": "send_intent",
        "project_id": project_id,
        "message_id": message_id,
        "nonce": nonce,
        "status": "intent",
    }
    if content_hash is not None:
        record["content_sha256"] = content_hash
    if content_len is not None:
        record["content_len"] = content_len
    for key, value in (extra or {}).items():
        if key in record or key in ("seq", "ts", "content", "content_sha256", "content_len"):
            raise ValueError("send_intent extra field not allowed: %r" % key)
        record[key] = value
    return append_record(log_path, record)


def send_confirm(log_path, message_id, outcome):
    """Step 2 of the send transaction: record the result AFTER sending.

    outcome: "sent" (receiver confirmed) or "failed" (definitely not sent).
    A result that cannot be confirmed is NOT a confirm — use
    mark_uncertain() instead (condition 4).
    """
    if outcome not in ("sent", "failed"):
        raise ValueError("outcome must be 'sent' or 'failed'")
    record = {
        "kind": "send_success" if outcome == "sent" else "send_failed",
        "message_id": message_id,
        "status": outcome,
    }
    return append_record(log_path, record)


def mark_uncertain(log_path, message_id, reason=""):
    """Mark a send UNCERTAIN: it may have gone through, we cannot verify.

    After this, run.py must PAUSE the project — never auto-resend.
    """
    record = {
        "kind": "send_uncertain",
        "message_id": message_id,
        "status": "uncertain",
        "reason": reason,
    }
    return append_record(log_path, record)


def send_reconciled(log_path, message_id, outcome, reason="",
                    evidence=None):
    """Record a late-receipt reconciliation (HOTFIX 5, P2).

    outcome: "sent" (a late receipt proved delivery) or "failed"
    (a late receipt proved it was definitely not sent). This is
    the ONLY way to change an UNCERTAIN transaction's status after
    its outcome was recorded: the one-outcome rule forbids a second
    send_success / send_failed / send_uncertain, so the upgrade is
    a separate kind, allowed only after a send_uncertain and only
    once per message_id (enforced by _check_dedup). The original
    send_uncertain record stands as history; this record is the
    durable audit trail of the reconciliation, with the receipt
    evidence and the reason. It NEVER triggers a re-send.
    """
    if outcome not in ("sent", "failed"):
        raise ValueError("outcome must be 'sent' or 'failed'")
    record = {
        "kind": "send_reconciled",
        "message_id": message_id,
        "status": outcome,
        "reason": reason,
    }
    if evidence is not None:
        record["evidence"] = evidence
    return append_record(log_path, record)


def pending_intents(log_path):
    """message_ids with a send_intent but no outcome record yet."""
    records = read_records(log_path)
    intents = {}
    settled = set()
    for rec in records:
        kind = rec.get("kind")
        mid = rec.get("message_id")
        if kind == "send_intent" and mid:
            intents[mid] = rec
        elif kind in ("send_success", "send_failed", "send_uncertain") and mid:
            settled.add(mid)
    return [mid for mid in intents if mid not in settled]


def list_uncertain(log_path):
    records = read_records(log_path)
    return [rec for rec in records if rec.get("kind") == "send_uncertain"]


def reconcile(log_path, verify_fn=None):
    """Reconcile pending intents after a restart (condition 4).

    verify_fn(message_id) must return one of:
      "sent"     — the receiver confirms it has the message
      "not_sent" — the receiver confirms it does NOT have it
      "unknown"  — cannot verify (no connection / receiver cannot confirm)
    If verify_fn is None, every pending intent is marked UNCERTAIN
    (the safe default: never guess, never auto-resend).

    Returns {"reconciled": [...], "uncertain": [...]}.
    """
    result = {"reconciled": [], "uncertain": []}
    for mid in pending_intents(log_path):
        verdict = "unknown"
        if verify_fn is not None:
            try:
                verdict = verify_fn(mid)
            except Exception:
                verdict = "unknown"
        if verdict == "sent":
            send_confirm(log_path, mid, "sent")
            result["reconciled"].append({"message_id": mid,
                                         "verdict": "sent"})
        elif verdict == "not_sent":
            send_confirm(log_path, mid, "failed")
            result["reconciled"].append({"message_id": mid,
                                         "verdict": "not_sent"})
        else:
            mark_uncertain(log_path, mid,
                           reason="could not verify with receiver on restart")
            result["uncertain"].append(mid)
    return result


def _integrity_ok(rec):
    """The stored content hash and length match the stored content."""
    content = rec.get("content")
    return isinstance(content, str) and rec.get("content_sha256") == _content_hash(content) \
        and rec.get("content_len") == len(content)


def sender_for_origin(origin):
    """The sender a reply from this page origin has (as the adapter derives it)."""
    origin = origin or ""
    return "chatgpt" if "chatgpt.com" in origin else "muse" if "muse.ai" in origin else None


SENT_MESSAGE_SENDER = "muse"   # run.py records every sent message as the Muse session's


MULTI_SENT_SENDER = "relay"   # multi-agent projects (relay_app): the relay sends, each agent replies


def _expected_sender(key, item):
    if item.get("_multi"):
        # relay_app projects (engine "multi"): a reply's sender is the agent it came from
        # (the send's site is the agent id); every sent message is the relay's
        return item.get("site") if key[0] == "consumption" else MULTI_SENT_SENDER
    return sender_for_origin(item.get("_origin")) if key[0] == "consumption" else SENT_MESSAGE_SENDER


def project_view(records, project_id):
    """RC15 candidate 8: the effective transcript and the recovery gate of a project,
    from ONE replay of the append-only ledger in order.

    For a collaboration project (one with a kind="project" record):
    - every final consumption (adapter_op read_latest, status ok, detail
      "final:<send nonce>") and every confirmed send (send_success, or
      send_reconciled "sent") of the project, on any site, opens an item;
    - a message becomes EFFECTIVE (part of the transcript, counted in turns) only
      if it closes an open item: its stored hash/length match its content, it
      names the item (received: read_nonce; sent: send_nonce or message_id), and
      received: same reply_to_nonce and origin, the sender of that origin, content
      hash equal to the consumed content's; sent: sender "muse", content hash equal
      to the send's; and its turn_number is
      exactly the last effective turn + 1. A consumption whose own stored hash or
      length does not match its content can never be closed;
    - any other message is REJECTED (kept in the ledger as audit history, not
      effective): wrong reference, content, origin or turn, integrity failure,
      a duplicate of an item already closed, or any message while an item is
      open that it does not close. Only a message without any reference, written
      while nothing is open, is accepted as before (older ledgers).
    The items still open are the blockers. Everything returned is content-free
    except "effective" (the message records themselves). Records are never
    modified. Items must be closed in event order (the order of the final
    consumption or of the send confirmation in the ledger): a message for any
    item but the earliest open one is rejected (out_of_order); if the ledger's
    sequence numbers do not establish that order, nothing can be closed
    (recovery_order_unknown). A project without a project record is returned
    unchanged."""
    msgs = [r for r in records if r.get("kind") == "message" and r.get("project_id") == project_id]
    if not project_id or not any(r.get("kind") == "project" and r.get("project_id") == project_id
                                 for r in records):
        return {"collaboration": False, "effective": msgs, "rejected": [], "blockers": [],
                "next_recoverable": None}
    intents_by_mid, site_of, latest_on_site = {}, {}, {}
    open_items, closed = {}, set()
    effective, rejected = [], []
    turn = 0
    multi = any(r.get("kind") == "project" and r.get("project_id") == project_id and r.get("engine") == "multi"
                for r in records)
    # Recovery order is the authoritative event order: the ledger sequence of the
    # event that opened each item (final consumption; send_success /
    # send_reconciled), never the operator's order or the send_intent's. It is
    # known only while every record carries a strictly increasing seq.
    prev_seq, order_known = 0, True
    for rec in records:
        seq = rec.get("seq")
        if isinstance(seq, int) and not isinstance(seq, bool) and seq > prev_seq:
            prev_seq = seq
        else:
            order_known = False
        kind = rec.get("kind")
        if kind == "send_intent" and rec.get("project_id") == project_id:
            intents_by_mid[rec.get("message_id")] = rec
            site_of[rec.get("nonce")] = rec.get("site")
            latest_on_site[rec.get("site")] = rec.get("nonce")
        elif kind == "adapter_op" and rec.get("op") == "read_latest" and rec.get("status") == "ok" \
                and (rec.get("project_id") or "") == project_id \
                and str(rec.get("detail") or "").startswith("final:"):
            x = str(rec["detail"])[len("final:"):]
            ok = _integrity_ok(rec)
            open_items[("consumption", rec.get("nonce"))] = {
                "kind": "unrecorded_final_consumption" if ok else "consumption_integrity_failed",
                "site": site_of.get(x), "read_nonce": rec.get("nonce"), "reply_to_nonce": x,
                "ledger_seq": rec.get("seq"), "event_seq": rec.get("seq"), "_origin": rec.get("origin"),
                "_hash": _content_hash(rec["content"]) if ok else None, "_multi": multi}
        elif kind == "send_success" or (kind == "send_reconciled" and rec.get("status") == "sent"):
            intent = intents_by_mid.get(rec.get("message_id"))
            if intent is not None and ("send", intent.get("nonce")) not in closed:
                # a send without a recorded content hash (older ledger) cannot be
                # verified, so it can never be closed (like a failed consumption)
                open_items.setdefault(("send", intent.get("nonce")), {
                    "kind": "unrecorded_confirmed_send" if intent.get("content_sha256")
                    else "unverifiable_confirmed_send", "site": intent.get("site"),
                    "message_id": intent.get("message_id"), "send_nonce": intent.get("nonce"),
                    "ledger_seq": intent.get("seq"), "event_seq": rec.get("seq"),
                    "_hash": intent.get("content_sha256"), "_multi": multi})
        elif kind == "message" and rec.get("project_id") == project_id:
            key, conflict = None, False
            if rec.get("status") == "received" and rec.get("read_nonce"):
                key = ("consumption", rec.get("read_nonce"))
            elif rec.get("status") == "sent":
                by_mid = intents_by_mid.get(rec.get("message_id"))
                if rec.get("send_nonce"):
                    key = ("send", rec.get("send_nonce"))
                    # a message_id that is another send's names a different transaction
                    conflict = by_mid is not None and by_mid.get("nonce") != rec.get("send_nonce")
                elif by_mid is not None:
                    key = ("send", by_mid.get("nonce"))
            item = open_items.get(key) if key else None
            reason = None
            if not _integrity_ok(rec):
                reason = "message_integrity_failed"
            elif conflict:
                reason = "conflicting_references"
            elif item is not None:
                if item["kind"] in ("consumption_integrity_failed", "unverifiable_confirmed_send"):
                    reason = item["kind"]
                elif not order_known:
                    reason = "recovery_order_unknown"
                elif key != next(iter(open_items)):  # ordering guard: only the earliest open item
                    reason = "out_of_order"
                elif key[0] == "consumption" and rec.get("reply_to_nonce") != item["reply_to_nonce"]:
                    reason = "wrong_transaction"
                elif key[0] == "consumption" and rec.get("origin") != item["_origin"]:
                    reason = "wrong_origin"
                elif _expected_sender(key, item) is None or rec.get("sender") != _expected_sender(key, item):  # sender check
                    reason = "wrong_sender"
                elif item["_hash"] is not None and _content_hash(rec["content"]) != item["_hash"]:  # recovery content check
                    reason = "wrong_content"
                elif rec.get("turn_number") != turn + 1:
                    reason = "wrong_turn"
            elif key in closed:
                reason = "duplicate_recovery_record"
            elif key is not None:
                reason = "no_matching_record"
            elif open_items:
                reason = "project_blocked"
            if reason:
                rejected.append({"message_id": rec.get("message_id"), "ledger_seq": rec.get("seq"),
                                 "reason": reason})
                continue
            effective.append(rec)
            if item is not None:
                del open_items[key]
                closed.add(key)
                turn = rec["turn_number"]
            elif isinstance(rec.get("turn_number"), int):
                turn = max(turn, rec["turn_number"])
    for key, item in open_items.items():
        item["_latest_on_site"] = key[0] != "consumption" or latest_on_site.get(item["site"]) == item["reply_to_nonce"]
    scope = list(open_items.values())  # project-wide: every unresolved item of the project
    blockers = [{k: v for k, v in item.items() if not k.startswith("_")} for item in scope]
    if blockers and not order_known:
        blockers.append({"kind": "recovery_order_unknown"})
    return {"collaboration": True, "effective": effective, "rejected": rejected, "blockers": blockers,
            # the only item that may be recovered now (blockers are in event order)
            "next_recoverable": blockers[0]["ledger_seq"] if blockers and order_known else None}


def recovery_blockers(records, project_id):
    """RC15 candidate 8: the project-wide recovery gate (the one authoritative check):
    the items of project_view() that no effective message has closed. Content-free
    references; empty when not blocked; standalone use (no project record) is never
    blocked."""
    return project_view(records, project_id)["blockers"]


def project_recovery_blockers(log_path, project_id):
    """recovery_blockers() on the ledger file. An unreadable ledger cannot prove
    that nothing is unresolved: it blocks (ledger_integrity_unknown)."""
    if not project_id:
        return []
    try:
        records = read_records(log_path)
    except (ValueError, OSError):
        return [{"kind": "ledger_integrity_unknown"}]
    return recovery_blockers(records, project_id)


def verify_log(log_path):
    """Recompute hashes; report corrupt / out-of-order / duplicate records."""
    try:
        records = read_records(log_path)
    except ValueError:
        # RC15 candidate 7: a record that is not JSON (a torn write) is reported,
        # not raised: the ledger's integrity cannot be established.
        return {"records": None, "problems": [{"seq": None, "problem": "unreadable_record"}], "ok": False}
    problems = []
    prev_seq = 0
    seen_message_ids = set()
    seen_nonces = set()
    # RC15 candidate 7: the final reply of a send transaction is consumed once
    # (adapter read_latest records detail "final:<send nonce>").
    seen_finals = set()
    for rec in records:
        if rec.get("seq") != prev_seq + 1:
            problems.append(
                {"seq": rec.get("seq"), "problem": "seq_not_monotonic"})
        prev_seq = rec.get("seq", prev_seq)
        content = rec.get("content")
        if content is not None:
            if rec.get("content_sha256") != _content_hash(content):
                problems.append(
                    {"seq": rec.get("seq"), "problem": "hash_mismatch"})
            if rec.get("content_len") != len(content):
                problems.append(
                    {"seq": rec.get("seq"), "problem": "length_mismatch"})
        if rec.get("kind") == "message" and rec.get("message_id"):
            if rec["message_id"] in seen_message_ids:
                problems.append({"seq": rec.get("seq"),
                                 "problem": "duplicate_message_id"})
            seen_message_ids.add(rec["message_id"])
        if rec.get("nonce"):
            if rec["nonce"] in seen_nonces:
                problems.append({"seq": rec.get("seq"),
                                 "problem": "duplicate_nonce"})
            seen_nonces.add(rec["nonce"])
        detail = rec.get("detail")
        if rec.get("kind") == "adapter_op" and rec.get("op") == "read_latest" and \
                rec.get("status") == "ok" and isinstance(detail, str) and detail.startswith("final:"):
            key = (rec.get("project_id") or "", detail)
            if key in seen_finals:
                problems.append({"seq": rec.get("seq"),
                                 "problem": "duplicate_final_consumption"})
            seen_finals.add(key)
    return {"records": len(records), "problems": problems,
            "ok": len(problems) == 0}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Agent Relay state file log")
    sub = parser.add_subparsers(dest="command", required=True)
    p_append = sub.add_parser("append")
    p_append.add_argument("--log", required=True)
    p_append.add_argument("--record-file", required=True)
    p_intent = sub.add_parser("send-intent")
    p_intent.add_argument("--log", required=True)
    p_intent.add_argument("--project-id", default="")
    p_intent.add_argument("--message-id", required=True)
    p_intent.add_argument("--nonce", required=True)
    p_intent.add_argument("--content-hash", default=None)
    p_intent.add_argument("--content-len", type=int, default=None)
    p_confirm = sub.add_parser("send-confirm")
    p_confirm.add_argument("--log", required=True)
    p_confirm.add_argument("--message-id", required=True)
    p_confirm.add_argument("--outcome", required=True,
                           choices=["sent", "failed"])
    p_unc = sub.add_parser("mark-uncertain")
    p_unc.add_argument("--log", required=True)
    p_unc.add_argument("--message-id", required=True)
    p_unc.add_argument("--reason", default="")
    p_rec = sub.add_parser("reconcile")
    p_rec.add_argument("--log", required=True)
    p_rec.add_argument("--verify-cmd", default=None,
                       help="command run as: <cmd> {message_id}; must print "
                            "sent / not_sent / unknown on stdout")
    p_unclist = sub.add_parser("uncertain")
    p_unclist.add_argument("--log", required=True)
    p_last = sub.add_parser("last")
    p_last.add_argument("--log", required=True)
    p_verify = sub.add_parser("verify")
    p_verify.add_argument("--log", required=True)
    p_count = sub.add_parser("count")
    p_count.add_argument("--log", required=True)
    args = parser.parse_args(argv)

    try:
        if args.command == "append":
            try:
                with open(args.record_file, "r", encoding="utf-8") as f:
                    record = json.load(f)
            except (OSError, ValueError) as e:
                print(f"file_log: error: cannot read record file: {e}",
                      file=sys.stderr)
                return 2
            saved = append_record(args.log, record)
            print(json.dumps({"status": "appended", "seq": saved["seq"],
                              "message_id": saved.get("message_id")},
                             ensure_ascii=False))
            return 0
        if args.command == "send-intent":
            saved = send_intent(args.log, args.project_id, args.message_id,
                                args.nonce, args.content_hash,
                                args.content_len)
            print(json.dumps({"status": "intent_recorded",
                              "seq": saved["seq"],
                              "message_id": saved["message_id"]},
                             ensure_ascii=False))
            return 0
        if args.command == "send-confirm":
            saved = send_confirm(args.log, args.message_id, args.outcome)
            print(json.dumps({"status": "outcome_recorded",
                              "seq": saved["seq"],
                              "message_id": saved["message_id"],
                              "outcome": args.outcome},
                             ensure_ascii=False))
            return 0
        if args.command == "mark-uncertain":
            saved = mark_uncertain(args.log, args.message_id, args.reason)
            print(json.dumps({"status": "marked_uncertain",
                              "seq": saved["seq"],
                              "message_id": saved["message_id"]},
                             ensure_ascii=False))
            return 0
        if args.command == "reconcile":
            verify_fn = None
            if args.verify_cmd:
                def verify_fn(mid, cmd=args.verify_cmd):
                    rendered = cmd.replace("{message_id}", mid)
                    out = subprocess.run(rendered, shell=True,
                                         capture_output=True, text=True,
                                         timeout=30)
                    verdict = (out.stdout or "").strip().split()[0] \
                        if (out.stdout or "").strip() else "unknown"
                    return verdict if verdict in (
                        "sent", "not_sent", "unknown") else "unknown"
            result = reconcile(args.log, verify_fn)
            print(json.dumps(result, ensure_ascii=False))
            return 0 if not result["uncertain"] else 1
        if args.command == "uncertain":
            print(json.dumps({"uncertain": list_uncertain(args.log)},
                             ensure_ascii=False))
            return 0
        if args.command == "last":
            records = read_records(args.log)
            print(json.dumps(records[-1] if records else {},
                             ensure_ascii=False))
            return 0
        if args.command == "verify":
            result = verify_log(args.log)
            print(json.dumps(result, ensure_ascii=False))
            return 0 if result["ok"] else 1
        if args.command == "count":
            print(json.dumps({"records": len(read_records(args.log))}))
            return 0
    except (ValueError, RuntimeError, OSError, TimeoutError) as e:
        print(f"file_log: error: {e}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
