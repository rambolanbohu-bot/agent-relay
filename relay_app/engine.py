"""Multi-agent collaboration engine.

Reuses the Candidate 8 core unchanged: Adapter (send transaction, reply binding, one
consumption of each final reply, project-wide recovery gate checked before and inside
the transaction lock), file_log (append-only ledger, dedup, effective-transcript replay,
recovery validation in event order) and locking (per-project lock -> tx lock -> ledger).

New here: N agents per discussion, modes, prompts, rounds/time limits, early stop,
synthesis, user interventions. The discussion's transcript and progress are derived from
the ledger, so a crash or restart never loses or repeats a step: an unrecorded step stops
behind the recovery gate until the user clicks Recover.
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

MODES = {
    "collaborate": "Collaborative discussion",
    "debate": "Multi-party debate",
    "review": "Independent review",
}
EXCERPT = 1800          # chars of another agent's latest position passed on (not the full history)
FINAL_EXCERPT = 3000
TERMINAL = ("completed", "stopped", "failed")


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _cut(text, n):
    text = (text or "").strip()
    return text if len(text) <= n else text[:n].rstrip() + " […]"


def parse_reply(text):
    lines = (text or "").splitlines()
    status = None
    for line in reversed(lines):
        m = re.match(r"^\W*STATUS\W*[:：]\s*(CONVERGED|CONTINUE)\b", line.strip(), re.I)
        if m:
            status = m.group(1).upper()
            break
    grab = lambda tag: [re.sub(r"^\W*%s\W*[:：]\s*" % tag, "", l.strip(), flags=re.I)  # noqa: E731
                        for l in lines if re.match(r"^\W*%s\W*[:：]" % tag, l.strip(), re.I)][:5]
    return {"status": status, "agreed": grab("AGREED"), "disagree": grab("DISAGREE")}


# -- prompts ---------------------------------------------------------------------------
TAIL = ("\n\nAt the end of your reply add up to 3 lines starting with 'AGREED:' (points you now "
        "accept) and up to 3 lines starting with 'DISAGREE:' (open disagreements), then one final "
        "line exactly 'STATUS: CONVERGED' if you believe the group has a well-argued, executable "
        "solution and you have nothing substantial to add, otherwise 'STATUS: CONTINUE'.")


def _header(d, agent, n):
    role = (" Your role: %s." % agent["role"]) if agent.get("role") else ""
    return ("[Agent Relay | %s | round %d | you are \"%s\"]%s Answer in the language of the question. "
            "Be concise (at most about 400 words). Agreement among AI agents is not proof: "
            "check facts and reasoning.\n\nQuestion:\n%s%s"
            % (MODES[d["mode"]], n, agent["name"], role, d["question"],
               ("\n\nUser's goal: " + d["goal"]) if d.get("goal") else ""))


def _requirements(d, since_round):
    new = [r["text"] for r in d.get("requirements", []) if r["round"] >= since_round]
    return ("\n\nAdditional requirements from the user:\n" + "\n".join("- " + t for t in new)) if new else ""


def _others(d, view, agent_id):
    parts = []
    for aid in d["agents"]:
        if aid == agent_id or aid in d.get("dropped", {}):
            continue
        latest = view["latest"].get(aid)
        if latest:
            parts.append("### %s\n%s" % (view["names"].get(aid, aid), _cut(latest, EXCERPT)))
    return "\n\n".join(parts)


def round_prompt(d, view, agent, n):
    h = _header(d, agent, n) + _requirements(d, 0 if n == 1 else n - 1)
    if n == 1:
        return h + ("\n\nGive your own independent initial proposal: approach, key steps, main risks."
                    + TAIL)
    others = _others(d, view, agent["id"])
    if d["mode"] == "debate":
        task = ("Challenge the other participants' arguments: question assumptions, point out logic gaps "
                "and missing evidence, compare cost, risk and feasibility, and propose better alternatives "
                "where you see them. Then state your current recommended position.")
    elif d["mode"] == "review":
        task = ("These are the other participants' independent analyses. Review them critically: what is "
                "correct, what is wrong or risky, what is missing. Then give your final assessment.")
    else:
        task = ("Read the other participants' latest positions. Add what they missed, point out errors "
                "and risks (also in your own earlier proposal), then give your revised proposal.")
    return h + "\n\nOther participants' latest positions:\n\n" + (others or "(none)") + "\n\n" + task + TAIL


def synthesis_prompt(d, view, agent):
    positions = "\n\n".join("### %s\n%s" % (view["names"].get(a, a), _cut(view["latest"].get(a), FINAL_EXCERPT))
                            for a in d["agents"] if view["latest"].get(a))
    disagree = sorted({x for a in d["agents"] for x in view["notes"].get(a, {}).get("disagree", [])})
    return (_header(d, agent, view["round"] + 1) + _requirements(d, 0) +
            "\n\nFinal positions of all participants:\n\n" + positions +
            ("\n\nOpen disagreements reported:\n" + "\n".join("- " + x for x in disagree) if disagree else "") +
            "\n\nWrite the final integrated solution for the user, based on the strongest arguments, not on "
            "majority. Keep genuine disagreements visible. Use exactly these Markdown sections:\n"
            "## Recommended solution\n## Rationale\n## Main alternatives\n## Risks and limitations\n"
            "## Unresolved disagreements\n## Next steps")


# -- engine ----------------------------------------------------------------------------
class Engine:
    def __init__(self, data_dir, registry, hooks=None, poll_s=3.0):
        """hooks: object with write(cmd) / wait(nonce, timeout) answering the Adapter (the
        browser transport, or a fake in tests)."""
        self.data_dir, self.registry, self.poll_s = data_dir, registry, poll_s
        self.adapter = Adapter(data_dir, mode="native_host")
        self.log_path = self.adapter.log_path
        os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
        self.ddir = os.path.join(data_dir, "discussions")
        os.makedirs(self.ddir, exist_ok=True)
        self.set_hooks(hooks)
        self._threads, self._flags = {}, {}
        self._lock = threading.RLock()
        for d in self.list():                      # a running discussion did not survive a restart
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
        return os.path.join(self.ddir, did + ".json")

    def get(self, did):
        with open(self._path(did), encoding="utf-8") as f:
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
                d["events"] = d["events"][-200:]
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
        agents = self.registry.all()
        names = {a: (agents.get(a) or {}).get("name", d.get("names", {}).get(a, a)) for a in d["agents"]}
        rounds, latest, notes, final, final_turn, round_turn = {}, {}, {}, None, 0, 0
        for m in pv["effective"]:
            r = m.get("round")
            if m.get("status") == "sent":
                rounds.setdefault(r, {}).setdefault(m.get("recipient"), {})["sent"] = True
            elif m.get("status") == "received":
                if isinstance(r, str) and r.startswith("final"):
                    final, final_turn = m["content"], m.get("turn_number", 0)
                    continue
                round_turn = m.get("turn_number", 0)
                e = rounds.setdefault(r, {}).setdefault(m["sender"], {})
                e["reply"] = m["content"]
                e.update(parse_reply(m["content"]))
                latest[m["sender"]], notes[m["sender"]] = m["content"], e
        numbered = [r for r in rounds if isinstance(r, int)]
        return {"discussion": d, "names": names, "rounds": rounds, "latest": latest, "notes": notes,
                "final": final, "final_current": final is not None and final_turn > round_turn,
                "round": max(numbered) if numbered else 0, "blockers": pv["blockers"],
                "uncertain": self._uncertain(records, did),
                "rejected": pv["rejected"], "turn": max([m.get("turn_number", 0) for m in pv["effective"]] or [0])}

    @staticmethod
    def _uncertain(records, did):
        """Agents whose latest send is UNCERTAIN and not yet answered by the user."""
        mids = {r["message_id"] for r in records if r.get("kind") in ("send_reconciled", "send_success", "send_failed")}
        unc = {r["message_id"] for r in records if r.get("kind") == "send_uncertain"}
        return sorted({r["site"] for r in records if r.get("kind") == "send_intent" and r.get("project_id") == did
                       and r["message_id"] in unc and r["message_id"] not in mids})

    # -- API ------------------------------------------------------------------------------
    def create(self, question, agents, mode="collaborate", goal="", max_rounds=3, max_minutes=30,
               synthesizer=None, reply_timeout_s=300):
        known = self.registry.all()
        if not question.strip():
            raise ValueError("enter a question")
        if mode not in MODES:
            raise ValueError("unknown mode")
        if len(agents) < 2 or len(set(agents)) != len(agents) or any(a not in known for a in agents):
            raise ValueError("choose at least two different registered agents")
        did = "D-" + time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)
        d = {"id": did, "question": question.strip(), "goal": goal.strip(), "mode": mode, "agents": list(agents),
             "names": {a: known[a]["name"] for a in agents}, "synthesizer": synthesizer or agents[0],
             "max_rounds": max(1, min(int(max_rounds), 10)), "max_minutes": max(1, min(int(max_minutes), 240)),
             "reply_timeout_s": int(reply_timeout_s), "status": "ready", "phase": "rounds",
             "requirements": [], "dropped": {}, "pending": {}, "created": time.time(), "events": []}
        with open(self._path(did), "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        file_log.append_record(self.log_path, {"kind": "project", "project_id": did, "engine": "multi",
                                               "topic": d["question"][:200], "status": "CREATED",
                                               "agents": list(agents)})
        return did

    def start(self, did):
        with self._lock:
            t = self._threads.get(did)
            if t and t.is_alive():
                return
            d = self.get(did)
            if d["status"] in TERMINAL and d["status"] != "completed":
                raise ValueError("discussion is %s" % d["status"])
            self._flags[did] = {"pause": False, "stop": False, "finish": False}
            self._update(did, status="running", started_at=d.get("started_at") or time.time(), note="running")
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
        """End the rounds now and write the final solution."""
        self._flags.setdefault(did, {})["finish"] = True
        d = self._update(did, phase="synthesis", note="user asked to end the discussion and synthesize")
        if d["status"] not in ("running", "pausing"):
            self.start(did)

    def add_requirement(self, did, text):
        v = self.view(did)
        d = v["discussion"]
        reqs = d.get("requirements", []) + [{"text": text.strip(), "round": v["round"] + 1}]
        fields = {"requirements": reqs}
        if d["status"] == "completed":                      # continue a finished discussion
            fields.update(phase="rounds", max_rounds=v["round"] + 1, status="ready")
        self._update(did, note="requirement added", **fields)

    def resolve_uncertain(self, did, agent_id, arrived):
        """The user checked the chat: did the message arrive? Never resent automatically."""
        with self._project_lock(did):
            records = file_log.read_records(self.log_path)
            done = {r["message_id"] for r in records if r.get("kind") == "send_reconciled"}
            intent = next((r for r in reversed(records) if r.get("kind") == "send_intent"
                           and r.get("project_id") == did and r.get("site") == agent_id), None)
            unc = intent and any(r.get("kind") == "send_uncertain" and r.get("message_id") == intent["message_id"]
                                 for r in records) and intent["message_id"] not in done
            if not unc:
                raise ValueError("no uncertain send for this agent")
            file_log.send_reconciled(self.log_path, intent["message_id"], "sent" if arrived else "failed",
                                     reason="confirmed by the user in the console")
        d = self.get(did)
        if arrived:
            with self._project_lock(did):
                self._record_sent(did, agent_id, d["pending"][agent_id]["text"], d["pending"][agent_id]["round"],
                                  intent["nonce"], intent["message_id"])
        self._update(did, note="%s: user says the message %s" % (agent_id, "arrived" if arrived else "did not arrive"))

    def recover(self, did):
        """Operator recovery (the user clicks Recover): record each unrecorded step from the
        ledger's own records, in event order. Nothing is re-sent or re-read from a page."""
        done = []
        with self._project_lock(did):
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
                           "status": "received", "round": sent.get("round"), "turn_number": turn,
                           "recovered_from_seq": seq}
                elif item["kind"] == "unrecorded_confirmed_send":
                    p = self.get(did)["pending"].get(item["site"])
                    if not p or _sha(p["text"]) != src.get("content_sha256"):
                        raise ValueError("the sent text of %s is not known; cannot recover" % item["site"])
                    rec = {"kind": "message", "project_id": did, "message_id": src["message_id"],
                           "send_nonce": src["nonce"], "sender": file_log.MULTI_SENT_SENDER,
                           "recipient": item["site"], "content": p["text"], "status": "sent",
                           "round": p["round"], "turn_number": turn, "recovered_from_seq": seq}
                else:
                    raise ValueError("cannot recover %s; the ledger needs manual inspection" % item["kind"])
                file_log.append_record(self.log_path, rec)
                done.append(seq)
        self._update(did, note="recovered %d step(s)" % len(done), status="paused", blockers=[])
        return done

    def export_markdown(self, did):
        v = self.view(did)
        d = v["discussion"]
        out = ["# %s" % d["question"].splitlines()[0][:120], "",
               "- Mode: %s" % MODES[d["mode"]], "- Agents: %s" % ", ".join(v["names"][a] for a in d["agents"]),
               "- Status: %s" % d["status"], ""]
        if d.get("goal"):
            out += ["**Goal:** " + d["goal"], ""]
        out += ["## Final solution", "", v["final"] or "_No final solution yet._", "", "## Discussion", ""]
        for r in sorted(x for x in v["rounds"] if isinstance(x, int)):
            out.append("### Round %d" % r)
            for a in d["agents"]:
                e = v["rounds"][r].get(a, {})
                if e.get("reply"):
                    out += ["", "#### %s" % v["names"][a], "", e["reply"]]
            out.append("")
        return "\n".join(out)

    # -- steps (each under the project lock; the Adapter takes the tx lock inside) --------
    def _record_sent(self, did, agent_id, text, rnd, nonce, mid):
        turn = self._turn(did) + 1
        file_log.append_record(self.log_path, {
            "kind": "message", "project_id": did, "message_id": mid, "send_nonce": nonce,
            "sender": file_log.MULTI_SENT_SENDER, "recipient": agent_id, "round": rnd,
            "turn_number": turn, "content": text, "status": "sent"})

    def _turn(self, did):
        pv = file_log.project_view(file_log.read_records(self.log_path), did)
        return max([m.get("turn_number", 0) for m in pv["effective"]] or [0])

    def _send(self, did, agent_id, text, rnd):
        d = self.get(did)
        pending = dict(d.get("pending", {}), **{agent_id: {"text": text, "round": rnd}})
        self._update(did, pending=pending)               # known before the send (for recovery)
        with self._project_lock(did):
            res = self.adapter.send(agent_id, text, did)
            if res.get("ok"):
                self._record_sent(did, agent_id, text, rnd, res["nonce"], res["message_id"])
        return res

    def _read(self, did, agent_id, rnd):
        with self._project_lock(did):
            res = self.adapter.read_latest(agent_id, did)
            if not (res.get("ok") and res.get("found")) or res.get("streaming"):
                return res
            records = file_log.read_records(self.log_path)
            op = next((r for r in reversed(records) if r.get("kind") == "adapter_op" and r.get("nonce") == res["nonce"]), {})
            reply_to = str(op.get("detail") or "")[len("final:"):] or None
            file_log.append_record(self.log_path, {
                "kind": "message", "project_id": did, "message_id": "m-" + res["nonce"], "read_nonce": res["nonce"],
                "reply_to_nonce": reply_to, "origin": res.get("origin"), "sender": agent_id, "round": rnd,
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

    def _blocked(self, did, res, agent_id):
        if res.get("error") == "manual_recovery_required":
            self._update(did, status="blocked", blockers=res.get("recovery") or [],
                         note="unrecorded step found: click Recover (nothing is re-sent)")
            raise _Stop(None)
        if res.get("uncertain") or res.get("delivery") == "uncertain":
            self._update(did, status="blocked",
                         note="%s: send outcome unknown; check the chat and answer in the console" % agent_id)
            raise _Stop(None)
        if res.get("delivery") == "not_sent" or "not_connected" in str(res.get("error")):
            self._update(did, status="paused", note="%s: not sent (%s). Open its chat tab / connect Chrome, "
                         "then Resume" % (agent_id, res.get("error")))
            raise _Stop(None)

    def _drop(self, did, agent_id, why):
        d = self.get(did)
        dropped = dict(d.get("dropped", {}), **{agent_id: why})
        self._update(did, dropped=dropped, note="%s left the discussion: %s" % (agent_id, why))

    def _exchange(self, did, rnd, prompts):
        """Send each agent its prompt (if not yet sent this round), then poll all for final replies."""
        v = self.view(did)
        for aid, text in prompts.items():
            self._check(did)
            if v["rounds"].get(rnd, {}).get(aid, {}).get("sent"):
                continue
            res = self._send(did, aid, text, rnd)
            if not res.get("ok"):
                self._blocked(did, res, aid)
                self._drop(did, aid, "send failed: %s" % res.get("error"))
            v = self.view(did)
        waiting = [a for a in prompts if a not in self.get(did).get("dropped", {})
                   and not self.view(did)["rounds"].get(rnd, {}).get(a, {}).get("reply")]
        d = self.get(did)
        deadline = time.monotonic() + d["reply_timeout_s"]
        while waiting:
            self._check(did)
            if self._flags.get(did, {}).get("finish") and not str(rnd).startswith("final") and \
                    any(self.view(did)["rounds"].get(rnd, {}).get(a, {}).get("reply") for a in prompts):
                return
            for aid in list(waiting):
                res = self._read(did, aid, rnd)
                if res.get("recorded"):
                    waiting.remove(aid)
                elif not res.get("ok"):
                    self._blocked(did, res, aid)
            if time.monotonic() > deadline:
                for aid in waiting:
                    self._drop(did, aid, "no final reply within %ds" % d["reply_timeout_s"])
                return
            if waiting:
                time.sleep(self.poll_s)

    def _active(self, d):
        return [a for a in d["agents"] if a not in d.get("dropped", {})]

    def _run(self, did):
        try:
            agents = self.registry.all()
            while True:
                d = self.get(did)
                v = self.view(did)
                if v["blockers"]:
                    self._update(did, status="blocked", blockers=v["blockers"], note="click Recover")
                    return
                if v["uncertain"]:
                    self._update(did, status="blocked", note="send outcome unknown for %s: answer in the console"
                                 % ", ".join(v["uncertain"]))
                    return
                active = self._active(d)
                if not active:
                    self._update(did, status="failed", note="no agent left")
                    return
                if d["phase"] == "rounds":
                    elapsed = (time.time() - d["started_at"]) / 60
                    last = v["round"]
                    complete = last and all(v["rounds"][last].get(a, {}).get("reply") for a in active)
                    rnd = last + 1 if (complete or not last) else last
                    limit = 2 if d["mode"] == "review" else d["max_rounds"]
                    converged = complete and last >= 2 and d["mode"] != "review" and \
                        all(v["notes"].get(a, {}).get("status") == "CONVERGED" for a in active)
                    if rnd > min(limit, d["max_rounds"]) or converged or elapsed > d["max_minutes"]:
                        why = "converged" if converged else ("time limit" if elapsed > d["max_minutes"] else "round limit")
                        self._update(did, phase="synthesis", note="rounds finished (%s)" % why)
                        continue
                    self._update(did, round=rnd, note="round %d" % rnd)
                    prompts = {a: round_prompt(d, v, dict(agents[a], id=a), rnd) for a in active}
                    self._exchange(did, rnd, prompts)
                    if self._flags.get(did, {}).get("finish"):
                        self._update(did, phase="synthesis")
                else:
                    replied = [a for a in active if v["rounds"].get(v["round"], {}).get(a, {}).get("reply")] or active
                    syn = d["synthesizer"] if d["synthesizer"] in replied else replied[0]
                    if not v["final_current"]:
                        label = "final-%d" % v["round"]
                        self._exchange(did, label, {syn: synthesis_prompt(d, v, dict(agents[syn], id=syn))})
                        if not self.view(did)["final_current"]:
                            self._update(did, status="failed", note="no final solution from %s" % syn)
                            return
                    self._update(did, status="completed", phase="done", note="final solution ready")
                    return
        except _Stop as s:
            if s.state:
                self._update(did, status=s.state, note=s.state)
        except Exception as error:                        # never die silently
            self._update(did, status="paused", note="error: %s; click Resume (unrecorded steps are recovered, never re-sent)" % error)


class _Stop(Exception):
    def __init__(self, state):
        super().__init__(state)
        self.state = state
