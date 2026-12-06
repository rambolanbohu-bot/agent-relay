"""Multi-agent collaboration engine.

Reuses the Candidate 8 core unchanged: Adapter (send transaction, reply binding, one
consumption of each final reply, project-wide recovery gate checked before and inside
the transaction lock), file_log (append-only ledger, dedup, effective-transcript replay,
recovery validation in event order) and locking.

This module adds: N agents with names and roles, explicit identity on every message
(sender / recipient / round / reply-to / type, in the chat, the ledger and the export),
@-mention scheduling (directed rounds), modes, bilingual prompts, round/time limits,
convergence, synthesis and user interventions. Progress is derived from the ledger, so a
restart never loses or repeats a step.
"""
import hashlib
import json
import os
import re
import secrets
import sys
import threading
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in ("orchestrator", "transport"):
    sys.path.insert(0, os.path.join(REPO, _p))
import file_log  # noqa: E402
from adapter import Adapter  # noqa: E402
from locking import FileLock  # noqa: E402

MODES = {"collaborate": "Collaborative discussion", "debate": "Multi-party debate", "review": "Independent review"}
MODE_ZH = {"collaborate": "协作讨论", "debate": "多方辩论", "review": "独立评审"}
TERMINAL = ("completed", "stopped", "failed")
PAIR_LIMIT = 2          # @ questions one agent may send another per discussion (no ping-pong)
USER = "user"           # sender id of the user (user_input records)


class UserError(ValueError):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _cut(text, n):
    text = (text or "").strip()
    return text if len(text) <= n else text[:n].rstrip() + " […]"


def detect_lang(text):
    return "zh" if re.search(r"[\u4e00-\u9fff]", text or "") else "en"


def parse_reply(text):
    lines = (text or "").splitlines()
    status = None
    for line in reversed(lines):
        m = re.match(r"^\W*(STATUS|状态)\W*[:：]\s*(CONVERGED|CONTINUE|已收敛|继续)", line.strip(), re.I)
        if m:
            status = "CONVERGED" if m.group(2).upper() in ("CONVERGED", "已收敛") else "CONTINUE"
            break
    def grab(tags):
        out = []
        for l in lines:
            m = re.match(r"^\W*(%s)\W*[:：]\s*(.+)$" % tags, l.strip(), re.I)
            if m:
                out.append(m.group(2).strip())
        return out[:5]
    return {"status": status, "agreed": grab("AGREED|同意"), "disagree": grab("DISAGREE|分歧")}


ALL_RE = r"@\s*(?:all agents|all|everyone|所有\s*agent|所有人|全部|大家)(?=[\s:：,，。.!?！？)）]|$)"


def parse_mentions(text, people):
    """@ lines in a message. people: {agent_id: display name}. Only exact participant names
    (case-insensitive) and the @all aliases count; anything else is ignored."""
    names = sorted(people.items(), key=lambda x: -len(x[1]))
    out = []
    for line in (text or "").splitlines():
        if "@" not in line:
            continue
        rest, targets = line, []
        everyone = bool(re.search(ALL_RE, rest, re.I))
        rest = re.sub(ALL_RE, " ", rest, flags=re.I)
        for aid, name in names:
            pat = r"@\s*" + re.escape(name) + r"(?=[\s:：,，。.!?！？)）]|$)"
            if name and re.search(pat, rest, re.I):
                targets.append(aid)
                rest = re.sub(pat, " ", rest, flags=re.I)
        if everyone or targets:
            body = re.sub(r"^[\s:：,，-]+", "", rest).strip()
            out.append({"all": everyone, "targets": targets, "text": body or line.strip()})
    return out


# -- message templates (zh / en) -----------------------------------------------------------
T = {
    "zh": {
        "head": "【Agent Relay】第{r}轮 · {mode}\n【发送者】Agent Relay 调度器{via}\n【接收者】@{to}\n【消息类型】{kind}\n"
                "【参与者】{people}\n【讨论主题】{q}{goal}",
        "via": "（转达 {who} 的提问）", "via_user": "（转达用户的要求）", "goal": "\n【讨论目标】{g}",
        "kind": {"proposal": "独立提案", "discussion": "交叉讨论", "debate": "辩论质疑", "review": "交叉评审",
                 "directed": "定向提问", "synthesis": "最终综合"},
        "rules": "请用提问所用的语言回答，简明扼要（约 400 字以内）。多个 AI 意见一致不等于事实正确，请核实事实与推理。"
                 "署名以 Agent Relay 标注的发送者为准。如需向某位参与者提问，请单独写一行：@名称：问题（@所有Agent：问题 表示问所有人），只能使用上面列出的名称。",
        "body": "【正文】\n", "you": "你是 @{me}{role}。",
        "role": "，职责：{r}", "pos": "【{who} · 第{r}轮发言】\n{t}", "q_to_you": "【{who} 向你提问】{t}",
        "user_req": "【用户 补充要求】{t}", "none": "（无）",
        "proposal": "请独立给出你的初步方案：思路、关键步骤、主要风险。",
        "discussion": "请阅读其他参与者的最新观点：补充遗漏，指出错误和风险（包括你自己之前的方案），然后给出修订后的方案。",
        "debate": "请质疑其他参与者的论点：检验假设，指出逻辑漏洞和证据不足，比较成本、风险与可行性，必要时提出更好的替代方案，然后说明你当前推荐的立场。",
        "review": "以下是其他参与者的独立分析。请批判性地审核：哪些正确，哪些错误或有风险，遗漏了什么，然后给出你的最终评估。",
        "directed": "请直接回答向你提出的问题；如有必要，可以用 @ 继续向其他参与者提问。",
        "others": "其他参与者的最新观点：",
        "tail": "\n\n结尾请写最多 3 行以 'AGREED:' 开头（你现在认同的要点）和最多 3 行以 'DISAGREE:' 开头（仍有分歧的问题），"
                "最后一行写 'STATUS: CONVERGED'（你认为已形成论证充分、可执行的方案且没有实质补充）或 'STATUS: CONTINUE'。",
        "synthesis": "请根据最有力的论证（而非多数意见）为用户撰写最终综合方案，保留真实存在的分歧，并注明关键观点来自哪位参与者。"
                     "严格使用以下 Markdown 小节：\n## 推荐方案\n## 推荐理由\n## 主要替代方案\n## 风险及限制\n## 尚未解决的分歧\n## 下一步",
        "missing": "注意：{who} 未参与最后一轮。", "disagree": "已报告的分歧：",
    },
    "en": {
        "head": "[Agent Relay] Round {r} · {mode}\n[From] Agent Relay coordinator{via}\n[To] @{to}\n[Type] {kind}\n"
                "[Participants] {people}\n[Question] {q}{goal}",
        "via": " (forwarding a question from {who})", "via_user": " (forwarding the user's requirement)",
        "goal": "\n[Goal] {g}",
        "kind": {"proposal": "Independent proposal", "discussion": "Cross-discussion", "debate": "Debate",
                 "review": "Cross-review", "directed": "Directed question", "synthesis": "Final synthesis"},
        "rules": "Answer in the language of the question. Be concise (about 400 words at most). Agreement among AI "
                 "agents is not proof: check facts and reasoning. Identity is the sender Agent Relay labels. To ask a "
                 "specific participant, write a separate line '@Name: question' ('@All: question' for everyone), "
                 "using only the names listed above.",
        "body": "[Message]\n", "you": "You are @{me}{role}.", "role": ", role: {r}",
        "pos": "[{who} · round {r}]\n{t}", "q_to_you": "[{who} asks you] {t}", "user_req": "[User requirement] {t}",
        "none": "(none)",
        "proposal": "Give your own independent initial proposal: approach, key steps, main risks.",
        "discussion": "Read the other participants' latest positions. Add what they missed, point out errors and risks "
                      "(also in your own earlier proposal), then give your revised proposal.",
        "debate": "Challenge the other participants' arguments: question assumptions, point out logic gaps and missing "
                  "evidence, compare cost, risk and feasibility, propose better alternatives where you see them. Then "
                  "state your current recommended position.",
        "review": "These are the other participants' independent analyses. Review them critically: what is correct, what "
                  "is wrong or risky, what is missing. Then give your final assessment.",
        "directed": "Answer the questions addressed to you directly; if needed, @ other participants with follow-up questions.",
        "others": "Other participants' latest positions:",
        "tail": "\n\nAt the end of your reply add up to 3 lines starting with 'AGREED:' (points you now accept) and up to "
                "3 lines starting with 'DISAGREE:' (open disagreements), then one final line exactly 'STATUS: CONVERGED' "
                "if you believe the group has a well-argued, executable solution and you have nothing substantial to "
                "add, otherwise 'STATUS: CONTINUE'.",
        "synthesis": "Write the final integrated solution for the user, based on the strongest arguments, not on "
                     "majority. Keep genuine disagreements visible and say which participant a key point came from. Use "
                     "exactly these Markdown sections:\n## Recommended solution\n## Rationale\n## Main alternatives\n"
                     "## Risks and limitations\n## Unresolved disagreements\n## Next steps",
        "missing": "Note: {who} did not take part in the last round.", "disagree": "Open disagreements reported:",
    },
}


def label(d, aid):
    name, role = d["names"].get(aid, aid), d.get("roles", {}).get(aid)
    return "%s（%s）" % (name, role) if role and d["lang"] == "zh" else ("%s (%s)" % (name, role) if role else name)


def header(d, aid, r, kind, asked_by=()):
    L = T[d["lang"]]
    via = ""
    if asked_by:
        who = [d["names"].get(a, a) if a != USER else ("用户" if d["lang"] == "zh" else "the user") for a in asked_by]
        via = L["via"].format(who=", ".join(who)) if any(a != USER for a in asked_by) else L["via_user"]
    people = ("、" if d["lang"] == "zh" else ", ").join(label(d, a) for a in d["agents"] if a not in d.get("dropped", {}))
    me = d["names"].get(aid, aid)
    role = L["role"].format(r=d["roles"][aid]) if d.get("roles", {}).get(aid) else ""
    return (L["head"].format(r=r, mode=(MODE_ZH if d["lang"] == "zh" else MODES)[d["mode"]], via=via,
                             to=label(d, aid), kind=L["kind"][kind], people=people, q=d["question"],
                             goal=L["goal"].format(g=d["goal"]) if d.get("goal") else "")
            + "\n" + L["you"].format(me=me, role=role) + " " + L["rules"] + "\n\n" + L["body"])


def build_prompt(d, v, aid, r, plan):
    """The message one agent receives this round (with explicit sender / recipient / type)."""
    L, n = T[d["lang"]], d.get("context_chars", 1800)
    questions = plan.get("questions", {}).get(aid, [])
    reqs = [q for q in d.get("requirements", []) if q["round"] == r and (not q.get("targets") or aid in q["targets"])]
    asked_by = sorted({q["from"] for q in questions} | ({USER} if reqs else set()))
    if r == 1:
        kind = "proposal"
    elif plan["kind"] == "directed":
        kind = "directed"
    else:
        kind = {"collaborate": "discussion", "debate": "debate", "review": "review"}[d["mode"]]
    parts = [header(d, aid, r, kind, asked_by)]
    for q in reqs:
        parts.append(L["user_req"].format(t=q["text"]))
    for q in questions:
        parts.append(L["q_to_you"].format(who=label(d, q["from"]), t=q["text"]))
    if kind == "directed":
        for asker in sorted({q["from"] for q in questions}):
            if v["latest"].get(asker):
                parts.append(L["pos"].format(who=label(d, asker), r=v["latest_round"][asker],
                                             t=_cut(v["latest"][asker], n)))
        parts.append(L["directed"])
    elif kind != "proposal":
        others = [L["pos"].format(who=label(d, a), r=v["latest_round"][a], t=_cut(v["latest"][a], n))
                  for a in d["agents"] if a != aid and a not in d.get("dropped", {}) and v["latest"].get(a)]
        parts.append(L["others"] + "\n\n" + ("\n\n".join(others) or L["none"]))
        parts.append(L[kind])
    else:
        parts.append(L["proposal"])
    return "\n\n".join(parts) + L["tail"]


def synthesis_prompt(d, v, aid, missing):
    L, n = T[d["lang"]], max(d.get("context_chars", 1800), 3000)
    parts = [header(d, aid, v["round"] + 1, "synthesis")]
    for q in d.get("requirements", []):
        parts.append(L["user_req"].format(t=q["text"]))
    parts += [L["pos"].format(who=label(d, a), r=v["latest_round"][a], t=_cut(v["latest"][a], n))
              for a in d["agents"] if v["latest"].get(a)]
    dis = sorted({x for a in d["agents"] for x in v["notes"].get(a, {}).get("disagree", [])})
    if dis:
        parts.append(L["disagree"] + "\n" + "\n".join("- " + x for x in dis))
    if missing:
        parts.append(L["missing"].format(who=", ".join(label(d, a) for a in missing)))
    parts.append(L["synthesis"])
    return "\n\n".join(parts)


# -- engine ----------------------------------------------------------------------------
class Engine:
    def __init__(self, data_dir, registry, hooks=None, poll_s=3.0):
        self.data_dir, self.registry, self.poll_s = data_dir, registry, poll_s
        self.adapter = Adapter(data_dir, mode="native_host")
        self.log_path = self.adapter.log_path
        os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
        self.ddir = os.path.join(data_dir, "discussions")
        os.makedirs(self.ddir, exist_ok=True)
        self.set_hooks(hooks)
        self._threads, self._flags = {}, {}
        self._lock = threading.RLock()
        for d in self.list():
            if d["status"] in ("running", "pausing"):
                self._update(d["id"], status="paused", note="interrupted (restart); click Resume")

    def set_hooks(self, hooks):
        self.hooks = hooks
        self.adapter.native_host_connected = lambda: self.hooks is not None
        if hooks is not None:
            self.adapter._write_command = hooks.write
            self.adapter._wait_outbox = hooks.wait

    # -- persistence ---------------------------------------------------------------
    def _path(self, did):
        if not re.match(r"^D-[\w-]+$", did or ""):
            raise UserError("not_found", "discussion not found")
        return os.path.join(self.ddir, did + ".json")

    def get(self, did):
        # Windows cannot replace this file while another thread holds it open.
        with self._lock, open(self._path(did), encoding="utf-8") as f:
            return json.load(f)

    def list(self):
        out = []
        for n in sorted(os.listdir(self.ddir)):
            if n.endswith(".json"):
                try:
                    out.append(self.get(n[:-5]))
                except (OSError, ValueError):
                    pass
        return sorted(out, key=lambda d: d.get("created", 0), reverse=True)

    def _update(self, did, note=None, **fields):
        with self._lock:
            d = self.get(did)
            d.update(fields)
            if note:
                d.setdefault("events", []).append({"t": time.time(), "text": note})
                d["events"] = d["events"][-300:]
            tmp = self._path(did) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self._path(did))
            return d

    def _project_lock(self, did):
        return FileLock(self.log_path + ".project-%s.lock" % _sha(did)[:16], timeout=30)

    # -- view derived from the ledger ----------------------------------------------------
    def view(self, did):
        d = self.get(did)
        records = file_log.read_records(self.log_path)
        pv = file_log.project_view(records, did)
        rounds, latest, latest_round, notes = {}, {}, {}, {}
        final, final_turn, round_turn, stream = None, 0, 0, []
        sent_meta = {}
        for m in pv["effective"]:
            r = m.get("round")
            if m.get("status") == "sent":
                rounds.setdefault(r, {}).setdefault(m.get("recipient"), {})["sent"] = True
                sent_meta[m.get("send_nonce")] = m
                stream.append({"seq": m.get("seq"), "from": "relay", "to": [m.get("recipient")], "round": r,
                               "type": m.get("msg_type"), "asked_by": m.get("asked_by") or [], "text": m["content"]})
            elif m.get("status") == "received":
                asked = (sent_meta.get(m.get("reply_to_nonce")) or {}).get("asked_by") or []
                entry = {"seq": m.get("seq"), "from": m["sender"], "to": asked or ["relay"], "round": r,
                         "type": "final" if str(r).startswith("final") else "reply", "text": m["content"],
                         "mentions": [t for x in parse_mentions(m["content"], d["names"]) for t in
                                      ([a for a in d["agents"] if a != m["sender"]] if x["all"] else x["targets"])]}
                stream.append(entry)
                if isinstance(r, str) and r.startswith("final"):
                    final, final_turn = m["content"], m.get("turn_number", 0)
                    continue
                round_turn = m.get("turn_number", 0)
                e = rounds.setdefault(r, {}).setdefault(m["sender"], {})
                e["reply"] = m["content"]
                e.update(parse_reply(m["content"]))
                latest[m["sender"]], latest_round[m["sender"]], notes[m["sender"]] = m["content"], r, e
        for rec in records:
            if rec.get("kind") == "user_input" and rec.get("project_id") == did:
                stream.append({"seq": rec.get("seq"), "from": USER, "to": rec.get("targets") or ["all"],
                               "round": rec.get("round"), "type": "requirement", "text": rec.get("content")})
        stream.sort(key=lambda x: x["seq"] or 0)
        return {"discussion": d, "names": d["names"], "rounds": rounds, "latest": latest, "latest_round": latest_round,
                "notes": notes, "final": final, "final_current": final is not None and final_turn > round_turn,
                "round": d.get("round", 0), "blockers": pv["blockers"], "rejected": pv["rejected"],
                "uncertain": self._uncertain(records, did), "stream": stream}

    @staticmethod
    def _uncertain(records, did):
        done = {r["message_id"] for r in records if r.get("kind") in ("send_reconciled", "send_success", "send_failed")}
        unc = {r["message_id"] for r in records if r.get("kind") == "send_uncertain"}
        return sorted({r["site"] for r in records if r.get("kind") == "send_intent" and r.get("project_id") == did
                       and r["message_id"] in unc and r["message_id"] not in done})

    # -- API ------------------------------------------------------------------------------
    def create(self, question, agents, mode="collaborate", goal="", max_rounds=2, max_minutes=30,
               synthesizer=None, reply_timeout_s=300, lang="auto", context_chars=1800):
        known = self.registry.all()
        if not (question or "").strip():
            raise UserError("need_question", "enter a question")
        if mode not in MODES:
            raise UserError("bad_mode", "unknown mode")
        if len(agents) < 2 or len(set(agents)) != len(agents) or any(a not in known for a in agents):
            raise UserError("need_two_agents", "choose at least two different agents")
        names = [known[a]["name"].strip().lower() for a in agents]
        if len(set(names)) != len(names):
            raise UserError("duplicate_names", "give each participant a different name")
        did = "D-" + time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)
        d = {"id": did, "question": question.strip(), "goal": (goal or "").strip(), "mode": mode, "agents": list(agents),
             "names": {a: known[a]["name"] for a in agents}, "roles": {a: known[a].get("role", "") for a in agents},
             "platforms": {a: known[a]["platform"] for a in agents},
             "lang": lang if lang in T else detect_lang(question), "synthesizer": synthesizer or agents[0],
             "max_rounds": max(1, min(int(max_rounds), 10)), "max_minutes": max(1, min(int(max_minutes), 240)),
             "reply_timeout_s": int(reply_timeout_s), "context_chars": max(300, min(int(context_chars), 6000)),
             "status": "ready", "phase": "rounds", "round": 0, "plans": {}, "pairs": {}, "requirements": [],
             "dropped": {}, "issues": {}, "issue_detail": {}, "pending": {}, "created": time.time(), "events": [],
             "models": {}}
        with open(self._path(did), "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        file_log.append_record(self.log_path, {"kind": "project", "project_id": did, "engine": "multi",
                                               "topic": d["question"][:200], "status": "CREATED", "agents": list(agents),
                                               "participants": {a: {"name": d["names"][a], "role": d["roles"][a],
                                                                    "platform": d["platforms"][a]} for a in agents}})
        return did

    def start(self, did):
        with self._lock:
            t = self._threads.get(did)
            if t and t.is_alive():
                return
            d = self.get(did)
            if d["status"] in ("stopped", "failed"):
                raise UserError("closed", "discussion is %s" % d["status"])
            self._flags[did] = {"pause": False, "stop": False, "finish": False}
            self._update(did, status="running", issues={}, started_at=d.get("started_at") or time.time(), note="running")
            t = threading.Thread(target=self._run, args=(did,), daemon=True)
            self._threads[did] = t
            t.start()

    def pause(self, did):
        self._flags.setdefault(did, {})["pause"] = True
        running = self._threads.get(did) and self._threads[did].is_alive()
        self._update(did, status="pausing" if running else "paused", note="pause requested")

    def stop(self, did):
        self._flags.setdefault(did, {})["stop"] = True
        if not (self._threads.get(did) and self._threads[did].is_alive()):
            self._update(did, status="stopped", note="stopped by the user")

    def finish(self, did):
        self._flags.setdefault(did, {})["finish"] = True
        d = self._update(did, phase="synthesis", note="user asked to end the discussion and synthesize")
        if d["status"] not in ("running", "pausing"):
            self.start(did)

    def drop(self, did, aid):
        """The user removes an agent that cannot answer (never done automatically)."""
        d = self.get(did)
        if aid not in d["agents"]:
            raise UserError("not_participant", "not a participant")
        self._update(did, dropped=dict(d.get("dropped", {}), **{aid: "removed by the user"}),
                     issues={k: v for k, v in d.get("issues", {}).items() if k != aid},
                     note="%s removed by the user" % d["names"][aid])

    def _unresolved(self, did, aid):
        return aid in self._uncertain(file_log.read_records(self.log_path), did)

    def replace(self, did, old, new):
        """The user swaps an agent that cannot continue for another registered agent. The old
        agent's completed messages stay; an unconfirmed send to it must be resolved first."""
        d, known = self.get(did), self.registry.all()
        if old not in d["agents"] or new not in known or new in d["agents"]:
            raise UserError("bad_replace", "choose a participant to replace and a new agent")
        if self._unresolved(did, old):
            raise UserError("resolve_uncertain_first", "first answer whether the last message to it arrived")
        name = known[new]["name"]
        if name.strip().lower() in {n.strip().lower() for a, n in d["names"].items() if a != old}:
            raise UserError("duplicate_names", "give each participant a different name")
        self._update(did, agents=d["agents"] + [new], names=dict(d["names"], **{new: name}),
                     roles=dict(d["roles"], **{new: known[new].get("role", "")}),
                     platforms=dict(d["platforms"], **{new: known[new]["platform"]}),
                     dropped=dict(d.get("dropped", {}), **{old: "replaced by %s" % name}),
                     issues={k: v for k, v in d.get("issues", {}).items() if k != old},
                     synthesizer=new if d["synthesizer"] == old else d["synthesizer"],
                     note="%s replaced by %s" % (d["names"][old], name))

    def set_synthesizer(self, did, aid):
        """Choose who writes the final solution (e.g. when the first choice ran out of quota).
        Uses the discussion so far; nobody re-discusses. The old one's unconfirmed send must be
        resolved first; its unanswered final request is simply no longer waited for."""
        d = self.get(did)
        if aid not in d["agents"] or aid in d.get("dropped", {}):
            raise UserError("not_participant", "not a participant")
        if self._unresolved(did, d["synthesizer"]):
            raise UserError("resolve_uncertain_first", "first answer whether the last message to it arrived")
        self._update(did, synthesizer=aid, note="final solution will be written by %s" % d["names"][aid])

    def add_requirement(self, did, text):
        """User input; '@Name ...' (or '@所有Agent') at any position targets those participants."""
        text = (text or "").strip()
        if not text:
            raise UserError("need_text", "enter a requirement")
        d = self.get(did)
        ms = parse_mentions(text, d["names"])
        if "@" in text and not ms:
            raise UserError("unknown_mention", "@ only the participants of this discussion")
        targets = None if (not ms or any(m["all"] for m in ms)) else sorted({t for m in ms for t in m["targets"]})
        r = d.get("round", 0) + 1 if d["status"] not in ("ready",) or d.get("round") else 1
        reqs = d.get("requirements", []) + [{"text": text, "round": r, "targets": targets}]
        file_log.append_record(self.log_path, {"kind": "user_input", "project_id": did, "sender": USER,
                                               "targets": targets, "round": r, "content": text})
        fields = {"requirements": reqs}
        if d["status"] == "completed":                         # continue a finished discussion
            fields.update(phase="rounds", max_rounds=max(d["max_rounds"], r), status="ready", started_at=time.time())
        self._update(did, note="user requirement added", **fields)

    def resolve_uncertain(self, did, agent_id, arrived):
        with self._project_lock(did):
            records = file_log.read_records(self.log_path)
            done = {r["message_id"] for r in records if r.get("kind") == "send_reconciled"}
            intent = next((r for r in reversed(records) if r.get("kind") == "send_intent"
                           and r.get("project_id") == did and r.get("site") == agent_id), None)
            unc = intent and any(r.get("kind") == "send_uncertain" and r.get("message_id") == intent["message_id"]
                                 for r in records) and intent["message_id"] not in done
            if not unc:
                raise UserError("no_uncertain", "no uncertain send for this agent")
            file_log.send_reconciled(self.log_path, intent["message_id"], "sent" if arrived else "failed",
                                     reason="confirmed by the user in the console")
            d = self.get(did)
            if arrived:
                p = d["pending"][agent_id]
                self._record_sent(did, agent_id, p["text"], p["round"], intent["nonce"], intent["message_id"],
                                  p.get("type"), p.get("asked_by"))
        self._update(did, note="%s: user says the message %s" % (d["names"][agent_id],
                                                                  "arrived" if arrived else "did not arrive"))

    def recover(self, did):
        """The user clicks Recover: record each unrecorded step from the ledger's own records,
        in event order. Nothing is re-sent or re-read from a page."""
        done = []
        with self._project_lock(did):
            d = self.get(did)
            for _ in range(50):
                records = file_log.read_records(self.log_path)
                pv = file_log.project_view(records, did)
                seq = pv["next_recoverable"]
                if seq is None:
                    break
                item = pv["blockers"][0]
                src = next(r for r in records if r.get("seq") == seq)
                turn = max([m.get("turn_number", 0) for m in pv["effective"]] or [0]) + 1
                if item["kind"] == "unrecorded_final_consumption":
                    sent = next((m for m in pv["effective"] if m.get("send_nonce") == item["reply_to_nonce"]), {})
                    rec = {"kind": "message", "project_id": did, "message_id": "m-" + item["read_nonce"],
                           "read_nonce": item["read_nonce"], "reply_to_nonce": item["reply_to_nonce"],
                           "origin": src.get("origin"), "sender": item["site"], "content": src["content"],
                           "sender_name": d["names"].get(item["site"]), "sender_role": d["roles"].get(item["site"]),
                           "msg_type": "reply", "status": "received", "round": sent.get("round"),
                           "turn_number": turn, "recovered_from_seq": seq}
                elif item["kind"] == "unrecorded_confirmed_send":
                    p = d["pending"].get(item["site"])
                    if not p or _sha(p["text"]) != src.get("content_sha256"):
                        raise UserError("recover_failed", "the sent text is not known; cannot recover")
                    rec = {"kind": "message", "project_id": did, "message_id": src["message_id"],
                           "send_nonce": src["nonce"], "sender": file_log.MULTI_SENT_SENDER,
                           "recipient": item["site"], "content": p["text"], "status": "sent", "round": p["round"],
                           "msg_type": p.get("type"), "asked_by": p.get("asked_by") or [],
                           "turn_number": turn, "recovered_from_seq": seq}
                else:
                    raise UserError("recover_failed", "cannot recover %s; inspect the log" % item["kind"])
                file_log.append_record(self.log_path, rec)
                done.append(seq)
        self._update(did, note="recovered %d step(s)" % len(done), status="paused")
        return done

    def export_markdown(self, did):
        v = self.view(did)
        d = v["discussion"]
        zh = d["lang"] == "zh"
        who = lambda a: ("用户" if zh else "User") if a == USER else (  # noqa: E731
            "Agent Relay" if a == "relay" else ("所有参与者" if zh else "all") if a == "all" else label(d, a))
        out = ["# %s" % d["question"].splitlines()[0][:120], "",
               ("- 模式：%s" if zh else "- Mode: %s") % (MODE_ZH if zh else MODES)[d["mode"]],
               ("- 参与者：%s" if zh else "- Participants: %s") % ", ".join(label(d, a) for a in d["agents"]),
               ("- 状态：%s" if zh else "- Status: %s") % d["status"], ""]
        if d.get("goal"):
            out += [("**目标：** " if zh else "**Goal:** ") + d["goal"], ""]
        syn = next((e["from"] for e in reversed(v["stream"]) if e["type"] == "final"), None)
        out += [("## 最终综合方案" if zh else "## Final solution") +
                (("（由 %s 撰写）" if zh else " (written by %s)") % who(syn) if syn else ""), "",
                v["final"] or ("_尚无最终方案_" if zh else "_No final solution yet._"), "",
                "## 讨论记录" if zh else "## Discussion", ""]
        for e in v["stream"]:
            if e["from"] == "relay":
                continue                      # the coordinator's prompts are in the log, not the transcript
            rnd = e["round"] if isinstance(e["round"], int) else ("综合" if zh else "synthesis")
            if e["to"] == ["relay"]:
                to = ("（%s）" if zh else " (%s)") % (("最终方案" if zh else "final solution") if e["type"] == "final"
                                                     else ("本轮任务" if zh else "round task"))
            else:
                to = (" → 回复 " if zh else " → replying to ") + ", ".join("@" + who(t) for t in e["to"])
            asks = (("，提问 " if zh else ", asks ") + ", ".join("@" + who(t) for t in e.get("mentions", []))) \
                if e.get("mentions") else ""
            head = ("### %s%s%s · 第%s轮" if zh else "### %s%s%s · round %s") % (who(e["from"]), to, asks, rnd)
            if e["from"] == USER:
                head = ("### 用户 → %s · 第%s轮" if zh else "### User → %s · round %s") % (
                    ", ".join("@" + who(t) for t in e["to"]), rnd)
            out += [head, "", e["text"], ""]
        return "\n".join(out)

    # -- steps ---------------------------------------------------------------------------
    def _turn(self, did):
        pv = file_log.project_view(file_log.read_records(self.log_path), did)
        return max([m.get("turn_number", 0) for m in pv["effective"]] or [0])

    def _record_sent(self, did, aid, text, rnd, nonce, mid, kind=None, asked_by=None):
        d = self.get(did)
        file_log.append_record(self.log_path, {
            "kind": "message", "project_id": did, "message_id": mid, "send_nonce": nonce,
            "sender": file_log.MULTI_SENT_SENDER, "recipient": aid, "recipient_name": d["names"].get(aid),
            "round": rnd, "msg_type": kind, "asked_by": asked_by or [], "turn_number": self._turn(did) + 1,
            "content": text, "status": "sent"})

    def _send(self, did, aid, text, rnd, kind, asked_by):
        d = self.get(did)
        pending = dict(d.get("pending", {}), **{aid: {"text": text, "round": rnd, "type": kind, "asked_by": asked_by}})
        self._update(did, pending=pending)
        with self._project_lock(did):
            res = self.adapter.send(aid, text, did)
            if res.get("ok"):
                self._record_sent(did, aid, text, rnd, res["nonce"], res["message_id"], kind, asked_by)
        return res

    def _read(self, did, aid, rnd):
        with self._project_lock(did):
            res = self.adapter.read_latest(aid, did)
            if not (res.get("ok") and res.get("found")) or res.get("streaming"):
                return res
            records = file_log.read_records(self.log_path)
            op = next((r for r in reversed(records) if r.get("kind") == "adapter_op" and r.get("nonce") == res["nonce"]), {})
            d = self.get(did)
            file_log.append_record(self.log_path, {
                "kind": "message", "project_id": did, "message_id": "m-" + res["nonce"], "read_nonce": res["nonce"],
                "reply_to_nonce": str(op.get("detail") or "")[len("final:"):] or None, "origin": res.get("origin"),
                "sender": aid, "sender_name": d["names"].get(aid), "sender_role": d["roles"].get(aid),
                "msg_type": "final" if str(rnd).startswith("final") else "reply", "round": rnd,
                "mentions": sorted({t for m in parse_mentions(res["content"], d["names"]) for t in
                                    ([a for a in d["agents"] if a != aid] if m["all"] else m["targets"])}),
                "turn_number": max([m.get("turn_number", 0) for m in
                                    file_log.project_view(records, did)["effective"]] or [0]) + 1,
                "content": res["content"], "status": "received"})
            res["recorded"] = True
        return res

    # -- the loop -------------------------------------------------------------------------
    def _check(self, did):
        f = self._flags.get(did, {})
        if f.get("stop"):
            raise _Stop("stopped")
        if f.get("pause"):
            raise _Stop("paused")

    def _set_issue(self, did, aid, code, detail=None):
        d = self.get(did)
        self._update(did, issues=dict(d.get("issues", {}), **{aid: code}),
                     issue_detail=dict(d.get("issue_detail", {}), **{aid: detail or code}),
                     note="%s: %s%s — paused for this agent; others continue" % (
                         d["names"].get(aid, aid), code, (" (%s)" % detail) if detail and detail != code else ""))

    @staticmethod
    def _send_issue(res):
        """None if sent; else the agent's issue code. A project-wide recovery block stops all."""
        if res.get("error") == "manual_recovery_required":
            raise _Recovery()
        if res.get("uncertain") or res.get("delivery") == "uncertain":
            return "uncertain"
        if not res.get("ok"):
            return "unavailable" if str(res.get("error", "")).startswith("agent_unavailable") else "not_sent"
        return None

    def _exchange(self, did, rnd, prompts):
        """prompts: {aid: (text, kind, asked_by)}. Per agent: an issue (unknown delivery, quota,
        error banner, not sent, no reply) pauses THAT agent only; independent agents keep going.
        An agent with an issue is never sent anything else and nothing is ever re-sent. The round
        is complete only when every target replied; otherwise the discussion pauses and says why."""
        v = self.view(did)
        unc = set(v["uncertain"])
        for aid, (text, kind, asked_by) in prompts.items():
            self._check(did)
            if aid in self.get(did).get("issues", {}) or v["rounds"].get(rnd, {}).get(aid, {}).get("sent"):
                continue
            if aid in unc:                                  # same agent: earlier message unresolved
                self._set_issue(did, aid, "uncertain")
                continue
            res = self._send(did, aid, text, rnd, kind, asked_by)
            code = self._send_issue(res)
            if code:
                self._set_issue(did, aid, code, res.get("error"))
            v = self.view(did)
        d = self.get(did)
        waiting = [a for a in prompts if a not in d.get("issues", {})
                   and not self.view(did)["rounds"].get(rnd, {}).get(a, {}).get("reply")]
        deadline = time.monotonic() + d["reply_timeout_s"]
        last_err = {}
        while waiting:
            self._check(did)
            if self._flags.get(did, {}).get("finish") and not str(rnd).startswith("final") and \
                    any(self.view(did)["rounds"].get(rnd, {}).get(a, {}).get("reply") for a in prompts):
                return
            for aid in list(waiting):
                res = self._read(did, aid, rnd)
                if res.get("recorded"):
                    waiting.remove(aid)
                elif res.get("error") == "manual_recovery_required":
                    raise _Recovery()
                elif str(res.get("error", "")).startswith("agent_unavailable"):
                    self._set_issue(did, aid, "unavailable", res["error"])    # no blind retries
                    waiting.remove(aid)
                elif not res.get("ok"):
                    last_err[aid] = res.get("error")   # e.g. tab not found yet: keep polling, report on timeout
            if waiting and time.monotonic() > deadline:
                for aid in waiting:
                    self._set_issue(did, aid, "no_reply", last_err.get(aid))
                waiting = []
            if waiting:
                time.sleep(self.poll_s)
        d = self.get(did)
        stuck = [a for a in prompts if a in d.get("issues", {}) and a not in d.get("dropped", {})
                 and not self.view(did)["rounds"].get(rnd, {}).get(a, {}).get("reply")]
        if stuck and not self._flags.get(did, {}).get("finish"):
            self._update(did, status="blocked" if any(d["issues"][a] == "uncertain" for a in stuck) else "paused",
                         note="waiting for %s: resolve, Resume, replace or remove it (completed replies are kept)"
                         % ", ".join(d["names"][a] for a in stuck))
            raise _Stop(None)

    def _active(self, d):
        return [a for a in d["agents"] if a not in d.get("dropped", {})]

    def _next_plan(self, d, v, active, r):
        """Who speaks in round r: everyone (full round) or only the @-mentioned agents
        (directed round). Questions per (asker, target) pair are capped (no ping-pong)."""
        questions, pairs, everyone, dropped_q = {}, dict(d.get("pairs", {})), False, 0
        prev = v["rounds"].get(r - 1, {}) if r > 1 else {}
        for src in d["agents"]:
            reply = prev.get(src, {}).get("reply")
            if not reply:
                continue
            for m in parse_mentions(reply, {a: d["names"][a] for a in active}):
                everyone |= m["all"]
                for t in ([a for a in active if a != src] if m["all"] else m["targets"]):
                    if t == src or t not in active:
                        continue
                    key = "%s>%s" % (src, t)
                    if pairs.get(key, 0) >= PAIR_LIMIT:
                        dropped_q += 1
                        continue
                    pairs[key] = pairs.get(key, 0) + 1
                    questions.setdefault(t, []).append({"from": src, "text": m["text"]})
        reqs = [q for q in d.get("requirements", []) if q["round"] == r]
        user_targets = {t for q in reqs if q.get("targets") for t in q["targets"] if t in active}
        full = r == 1 or everyone or any(not q.get("targets") for q in reqs) or \
            (d["mode"] == "review" and r == 2) or not (questions or user_targets)
        targets = list(active) if full else [a for a in active if a in questions or a in user_targets]
        return {"kind": "full" if full else "directed", "targets": targets, "questions": questions}, pairs, dropped_q

    def _run(self, did):
        try:
            agents_reg = self.registry.all()
            while True:
                d = self.get(did)
                v = self.view(did)
                if v["blockers"]:
                    self._update(did, status="blocked", note="click Recover")
                    return
                active = self._active(d)
                if len(active) < 2:
                    self._update(did, status="failed", note="fewer than two participants left")
                    return
                if any(a not in agents_reg for a in active):
                    self._update(did, status="paused", note="a participant was removed from the agent list")
                    return
                cur = d.get("round", 0)
                plan = d.get("plans", {}).get(str(cur))
                if d["phase"] == "rounds":
                    targets = [a for a in (plan or {}).get("targets", []) if a in active]
                    if plan and not all(v["rounds"].get(cur, {}).get(a, {}).get("reply") for a in targets):
                        self._exchange(did, cur, {a: (build_prompt(d, v, a, cur, plan),
                                                      "proposal" if cur == 1 else plan["kind"],
                                                      sorted({q["from"] for q in plan["questions"].get(a, [])}))
                                                  for a in targets})
                        if self._flags.get(did, {}).get("finish"):
                            self._update(did, phase="synthesis")
                        continue
                    r = cur + 1
                    elapsed = (time.time() - d["started_at"]) / 60
                    new_plan, pairs, capped = self._next_plan(d, v, active, r)
                    pending_q = bool(new_plan["questions"]) or any(q["round"] == r for q in d.get("requirements", []))
                    converged = cur >= 2 and d["mode"] != "review" and not pending_q and \
                        all(v["notes"].get(a, {}).get("status") == "CONVERGED" for a in active)
                    review_done = d["mode"] == "review" and cur >= 2 and not pending_q
                    if cur and (converged or review_done or cur >= d["max_rounds"] or elapsed > d["max_minutes"]):
                        why = "converged" if converged else "review done" if review_done else \
                            "time limit" if elapsed > d["max_minutes"] else "round limit"
                        if pending_q:
                            why += "; unanswered @ questions remain"
                        self._update(did, phase="synthesis", note="rounds finished (%s)" % why)
                        continue
                    plans = dict(d.get("plans", {}), **{str(r): new_plan})
                    note = "round %d (%s: %s)" % (r, new_plan["kind"], ", ".join(d["names"][a] for a in new_plan["targets"]))
                    if capped:
                        note += "; %d repeated @ question(s) not forwarded" % capped
                    self._update(did, round=r, plans=plans, pairs=pairs, note=note)
                else:
                    last = v["rounds"].get(cur, {})
                    replied = [a for a in active if v["latest"].get(a)]
                    if len(replied) < 2:
                        self._update(did, status="failed", note="not enough replies for a final solution")
                        return
                    missing = [a for a in (plan or {}).get("targets", active) if a in active and not last.get(a, {}).get("reply")]
                    ok = [a for a in active if a not in d.get("issues", {})]
                    syn = d["synthesizer"] if d["synthesizer"] in ok else None
                    if syn is None:
                        self._update(did, status="paused", note="%s cannot write the final solution: choose another "
                                     "agent (Advanced → writes the final solution), then Resume" % d["names"][d["synthesizer"]])
                        return
                    if not v["final_current"]:
                        self._exchange(did, "final-%d" % cur, {syn: (synthesis_prompt(d, v, syn, missing), "synthesis", [])})
                        if not self.view(did)["final_current"]:
                            self._update(did, status="failed", note="no final solution")
                            return
                    self._update(did, status="completed", phase="done", incomplete=missing,
                                 note="final solution ready" + (" (missing: %s)" % ", ".join(d["names"][a] for a in missing)
                                                                if missing else ""))
                    return
        except _Recovery:
            self._update(did, status="blocked", note="unrecorded step found: click Recover (nothing is re-sent)")
        except _Stop as s:
            if s.state:
                self._update(did, status=s.state, note=s.state)
        except Exception as error:                        # never die silently
            self._update(did, status="paused", note="error: %s; click Resume" % error)


class _Recovery(Exception):
    pass


class _Stop(Exception):
    def __init__(self, state):
        super().__init__(state)
        self.state = state
