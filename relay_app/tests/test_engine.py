"""Core tests of the multi-agent engine with a fake host (no browser, synthetic agents).

E01 two agents, collaborate: proposals, cross-critique, convergence, synthesis; turns and ledger
E02 three agents (and two chats of the same platform) without engine changes
E03 debate and review modes; review never shows others' work in round 1
E04 round limit and early "End & synthesize"; user requirement reaches the next round
E05 pause / resume / stop
E06 an agent that never replies is dropped; the others finish
E07 crash between the durable consumption and the message record: blocked, Recover, resume, no resend
E08 uncertain send: blocked, never resent; "it arrived" continues without a second send
E09 context passed on is the others' latest positions only (not the full history), truncated
E10 identity: every chat message names sender / recipient / round / type; ledger and export keep it
E11 @: an agent's @question schedules a directed round for the named agent only, with attribution;
    unknown names and self-mentions are ignored; mutual @ ping-pong is capped
E12 user @: a requirement '@Muse ...' goes to Muse only and is recorded with sender "user"
E13 Chinese discussion: Chinese headers and final sections; English stays English
E14 one agent's unknown delivery does not stop the others; that agent is never re-sent
E15 quota / frozen agent: paused alone, completed replies kept, no retry; replace it and finish
E16 the synthesizer runs out: choose another; the final uses the discussion, no re-discussion
E17 default: 2 rounds
"""
import re
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from relay_app import engine as E  # noqa: E402
from relay_app import platforms as P  # noqa: E402
from relay_app.registry import Registry  # noqa: E402

ORIGIN = {"chatgpt": "https://chatgpt.com", "muse": "https://muse.ai", "claude": "https://claude.ai"}


class FakeHost:
    """Each agent answers its latest message; replies stream once before they are final."""

    def __init__(self, registry, converge_at=2, silent=(), uncertain_once=(), mentions=None, unavailable=None):
        self.registry, self.converge_at, self.mentions = registry, converge_at, mentions or {}
        self.unavailable = unavailable or {}      # site -> predicate(last sent text): chat shows a quota banner
        self.silent, self.uncertain_once = set(silent), set(uncertain_once)
        self.pending, self.last, self.reads, self.sends = {}, {}, {}, []
        self.lock = threading.Lock()

    def write(self, cmd):
        self.pending[cmd["nonce"]] = cmd

    def wait(self, nonce, timeout):
        cmd = self.pending.pop(nonce)
        a = self.registry.all()[cmd["site"]]
        origin = ORIGIN[a["platform"]]
        if cmd["type"] == "send":
            with self.lock:
                self.sends.append((cmd["site"], cmd["text"]))
                self.last[cmd["site"]] = (cmd["nonce"], cmd["text"])
                self.reads[cmd["nonce"]] = 0
            if cmd["site"] in self.uncertain_once:
                self.uncertain_once.discard(cmd["site"])
                return {"envelope": {"type": "send_result", "nonce": nonce, "ok": True, "delivery": "uncertain",
                                     "origin": origin}}
            return {"envelope": {"type": "send_result", "nonce": nonce, "ok": True, "delivery": "message_sent",
                                 "message_id": "dom-" + nonce, "origin": origin}}
        if cmd["type"] == "read_latest":
            if cmd["site"] in self.silent or cmd["site"] not in self.last:
                return {"envelope": {"type": "read_result", "nonce": nonce, "found": False}}
            send_nonce, text = self.last[cmd["site"]]
            if self.unavailable.get(cmd["site"], lambda t: False)(text):
                return {"envelope": {"type": "read_result", "nonce": nonce, "found": False,
                                     "error": "agent_unavailable:quota", "origin": origin}}
            self.reads[send_nonce] += 1
            m = re.search(r"(?:第(\d+)轮|Round (\d+))", text)
            rnd = int(m.group(1) or m.group(2))
            final = "[Type] Final synthesis" in text or "【消息类型】最终综合" in text
            extra = self.mentions.get(cmd["site"], {})
            extra = extra(rnd) if callable(extra) else extra.get(rnd, "")
            body = ("## Recommended solution\nDo X.\n## Rationale\nBecause.\n## Main alternatives\nY.\n"
                    "## Risks and limitations\nZ.\n## Unresolved disagreements\nNone.\n## Next steps\nStart."
                    if final else "%s proposal r%d.\n%sAGREED: use tests\nDISAGREE: timeline\nSTATUS: %s"
                    % (a["name"], rnd, extra + "\n" if extra else "",
                       "CONVERGED" if rnd >= self.converge_at else "CONTINUE"))
            return {"envelope": {"type": "read_result", "nonce": nonce, "found": True, "content": body,
                                 "reply_to_nonce": send_nonce, "streaming": self.reads[send_nonce] == 1,
                                 "origin": origin}}
        return {"envelope": {"type": cmd["type"] + "_result", "nonce": nonce, "ok": True, "origin": origin}}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="relay-engine-")
        self.reg = Registry(self.dir, P.load())
        self.ids = [self.reg.upsert({"platform": p, "url": u, "name": n, "role": ro})["id"] for p, u, n, ro in (
            ("chatgpt", "https://chatgpt.com/c/test-a", "ChatGPT Plus", "总指挥"),
            ("muse", "https://muse.ai/chat/test-b", "Muse", "技术专家"),
            ("chatgpt", "https://chatgpt.com/c/test-c", "ChatGPT Business", "独立审核"))]

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def engine(self, **kw):
        self.host = FakeHost(self.reg, **kw)
        return E.Engine(self.dir, self.reg, self.host, poll_s=0.01)

    def run_to_end(self, e, did, timeout=20):
        deadline = time.time() + timeout
        while time.time() < deadline:
            st = e.get(did)["status"]
            if st in ("completed", "stopped", "failed", "blocked", "paused"):
                return st
            time.sleep(0.02)
        self.fail("discussion did not finish")

    def ledger_ok(self, e, did):
        self.assertTrue(E.file_log.verify_log(e.log_path)["ok"])
        v = e.view(did)
        self.assertEqual(v["blockers"], [])
        turns = [m["turn_number"] for m in E.file_log.project_view(E.file_log.read_records(e.log_path), did)["effective"]]
        self.assertEqual(turns, list(range(1, len(turns) + 1)))
        return v


def rnd_of(text):
    m = re.search(r"(?:第(\d+)轮|Round (\d+))", text)
    return int(m.group(1) or m.group(2))


class EngineTests(Base):
    def test_E01_two_agents_collaborate(self):
        e = self.engine(converge_at=2)
        did = e.create("How should we ship v1?", self.ids[:2], max_rounds=4)
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        v = self.ledger_ok(e, did)
        self.assertEqual(v["round"], 2)                         # converged at round 2, before the limit of 4
        self.assertIn("## Recommended solution", v["final"])
        self.assertEqual(len(self.host.sends), 2 * 2 + 1)       # 2 rounds x 2 agents + synthesis, nothing twice
        self.assertIn("timeline", " ".join(v["notes"][self.ids[0]]["disagree"]))
        md = e.export_markdown(did)
        self.assertIn("## Final solution", md)
        self.assertIn("ChatGPT Plus proposal r2", md)

    def test_E02_three_agents_same_platform_twice(self):
        e = self.engine(converge_at=3)
        did = e.create("Q3", self.ids, max_rounds=3)
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        v = self.ledger_ok(e, did)
        self.assertEqual(v["round"], 3)
        self.assertEqual(sorted(v["latest"]), sorted(self.ids))
        r2 = [t for a, t in self.host.sends if a == self.ids[2] and rnd_of(t) == 2][0]
        self.assertIn("ChatGPT Plus proposal r1", r2)
        self.assertIn("Muse proposal r1", r2)
        self.assertNotIn("ChatGPT Business proposal", r2)        # an agent never gets its own text back

    def test_E03_debate_and_review(self):
        e = self.engine(converge_at=1)
        did = e.create("Debate this", self.ids[:2], mode="debate", max_rounds=2)
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        self.assertTrue(any("Challenge the other participants" in t for _, t in self.host.sends))
        self.assertTrue(all("[From] Agent Relay coordinator" in t for _, t in self.host.sends))
        e = self.engine(converge_at=1)
        did = e.create("Review this", self.ids, mode="review", max_rounds=5)
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        v = self.ledger_ok(e, did)
        self.assertEqual(v["round"], 2)                          # review: independent + cross-review
        for a, t in self.host.sends:
            if rnd_of(t) == 1:
                self.assertNotIn("proposal r", t)                # independent: nobody sees others' work

    def test_E04_limits_finish_and_requirement(self):
        e = self.engine(converge_at=99)
        did = e.create("Q", self.ids[:2], max_rounds=2)
        e.add_requirement(did, "Keep the budget under 1000 EUR")
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        self.assertEqual(e.view(did)["round"], 2)                # round limit, not convergence
        self.assertTrue(all("1000 EUR" in t for a, t in self.host.sends if rnd_of(t) == 1))
        # finish early
        e = self.engine(converge_at=99)
        did = e.create("Q", self.ids[:2], max_rounds=9)
        e.finish(did)                                         # nothing said yet: no "final" without replies
        self.assertEqual(self.run_to_end(e, did), "failed")
        did = e.create("Q", self.ids[:2], max_rounds=9)
        e.start(did)
        end = time.time() + 10
        while len(e.view(did)["latest"]) < 2 and time.time() < end:
            time.sleep(0.01)
        e.finish(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        self.assertLess(e.view(did)["round"], 9)
        self.assertIsNotNone(e.view(did)["final"])
        # continue a completed discussion with a new requirement: one more round + a new final
        e.add_requirement(did, "Now also cover hiring")
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        self.assertTrue(e.view(did)["final_current"])
        self.assertTrue(any("hiring" in t for _, t in self.host.sends if "Final synthesis" not in t))

    def test_E05_pause_resume_stop(self):
        e = self.engine(converge_at=99)
        did = e.create("Q", self.ids[:2], max_rounds=5)
        e.pause(did)                                             # before start: start resets
        e.start(did)
        time.sleep(0.05)
        e.pause(did)
        self.assertEqual(self.run_to_end(e, did), "paused")
        sends = len(self.host.sends)
        time.sleep(0.1)
        self.assertEqual(len(self.host.sends), sends)            # nothing happens while paused
        e.start(did)
        time.sleep(0.05)
        e.stop(did)
        self.assertEqual(self.run_to_end(e, did), "stopped")
        self.ledger_ok(e, did)

    def test_E06_missing_reply_never_completes(self):
        e = self.engine(converge_at=2, silent=[self.ids[1]])
        did = e.create("Q", self.ids, max_rounds=3, reply_timeout_s=1)
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "paused")             # not completed without Muse
        d = e.get(did)
        self.assertEqual(d["issues"], {self.ids[1]: "no_reply"})
        self.assertIsNone(e.view(did)["final"])
        e.start(did)                                                    # resume: keeps waiting, no resend
        self.assertEqual(self.run_to_end(e, did), "paused")
        self.assertEqual(sum(1 for a, _ in self.host.sends if a == self.ids[1]), 1)
        e.drop(did, self.ids[1])                                        # only the user removes an agent
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        self.assertEqual(sum(1 for a, _ in self.host.sends if a == self.ids[1]), 1)

    def test_E07_crash_after_consumption_recover(self):
        e = self.engine(converge_at=2)
        did = e.create("Q", self.ids[:2], max_rounds=3)
        real = E.file_log.append_record
        state = {"crashed": False}

        def crash_on_first_received(path, rec):
            if rec.get("kind") == "message" and rec.get("status") == "received" and not state["crashed"]:
                state["crashed"] = True
                raise OSError("simulated crash before the message record")
            return real(path, rec)
        E.file_log.append_record = crash_on_first_received
        try:
            e.start(did)
            self.assertEqual(self.run_to_end(e, did), "paused")
        finally:
            E.file_log.append_record = real
        e2 = E.Engine(self.dir, self.reg, self.host, poll_s=0.01)          # restart
        e2.start(did)
        self.assertEqual(self.run_to_end(e2, did), "blocked")
        sends = len(self.host.sends)
        self.assertTrue(e2.view(did)["blockers"])
        self.assertEqual(len(e2.recover(did)), 1)
        e2.start(did)
        self.assertEqual(self.run_to_end(e2, did), "completed")
        v = self.ledger_ok(e2, did)
        self.assertEqual(len(self.host.sends), sends + 2 + 1)    # round 2 for both + synthesis; nothing resent
        self.assertEqual(len([s for s in self.host.sends if rnd_of(s[1]) == 1]), 2)

    def test_E08_uncertain_send_never_resent(self):
        e = self.engine(converge_at=2, uncertain_once=[self.ids[1]])
        did = e.create("Q", self.ids[:2], max_rounds=3)
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "blocked")
        self.assertEqual(e.view(did)["uncertain"], [self.ids[1]])
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "blocked")     # resume refuses while unknown
        n = len(self.host.sends)
        e.resolve_uncertain(did, self.ids[1], True)
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        self.ledger_ok(e, did)
        r1 = [a for a, t in self.host.sends if rnd_of(t) == 1]
        self.assertEqual(sorted(r1), sorted(self.ids[:2]))       # each round-1 message sent exactly once
        self.assertGreater(len(self.host.sends), n)

    def test_E09_context_is_latest_positions_only(self):
        e = self.engine(converge_at=99)
        did = e.create("Q", self.ids[:2], max_rounds=3)
        e.start(did)
        self.run_to_end(e, did)
        r3 = [t for a, t in self.host.sends if a == self.ids[0] and rnd_of(t) == 3][0]
        self.assertIn("Muse proposal r2", r3)
        self.assertNotIn("Muse proposal r1", r3)
        self.assertIn("[Muse (技术专家) · round 2]", r3)
        self.assertNotIn("ChatGPT Plus proposal", r3)
        self.assertEqual(E._cut("x" * 5000, 1800)[-3:], "[…]")


    def test_E10_identity_everywhere(self):
        e = self.engine(converge_at=2)
        did = e.create("Ship?", self.ids[:2], max_rounds=3)
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        to_muse = [t for a, t in self.host.sends if a == self.ids[1]][1]
        for part in ("[From] Agent Relay coordinator", "[To] @Muse (技术专家)", "[Type] Cross-discussion",
                     "Round 2", "ChatGPT Plus (总指挥)", "You are @Muse, role: 技术专家"):
            self.assertIn(part, to_muse)
        recs = [r for r in E.file_log.read_records(e.log_path) if r.get("kind") == "message"]
        got = [r for r in recs if r["status"] == "received" and r["round"] == 2]
        self.assertEqual(sorted((r["sender"], r["sender_name"], r["sender_role"], r["msg_type"]) for r in got),
                         sorted([(self.ids[0], "ChatGPT Plus", "总指挥", "reply"), (self.ids[1], "Muse", "技术专家", "reply")]))
        self.assertTrue(all(r["sender"] == "relay" and r["recipient"] and r["msg_type"] for r in recs if r["status"] == "sent"))
        self.assertTrue(all(r.get("reply_to_nonce") for r in got))
        md = e.export_markdown(did)
        self.assertIn("### Muse (技术专家) (round task) · round 1", md)
        self.assertIn("written by ChatGPT Plus (总指挥)", md)

    def test_E11_mentions_schedule_directed_rounds(self):
        A, B, C = self.ids
        e = self.engine(converge_at=99, mentions={
            A: {1: "@Muse: please check the engineering risk\n@Nobody: ignored\n@ChatGPT Plus: self is ignored"}})
        did = e.create("Q", self.ids, max_rounds=3)
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        r2 = [(a, t) for a, t in self.host.sends if rnd_of(t) == 2 and "Final synthesis" not in t]
        self.assertEqual([a for a, _ in r2], [B])                          # directed: only Muse speaks in round 2
        self.assertIn("[ChatGPT Plus (总指挥) asks you] please check the engineering risk", r2[0][1])
        self.assertIn("forwarding a question from ChatGPT Plus", r2[0][1])
        self.assertNotIn("asks you] ignored", r2[0][1])
        self.assertNotIn("asks you] self", r2[0][1])
        r3 = [a for a, t in self.host.sends if rnd_of(t) == 3 and "Final synthesis" not in t]
        self.assertEqual(sorted(r3), sorted(self.ids))                     # no more @: back to everyone
        v = e.view(did)
        reply = [x for x in v["stream"] if x["from"] == B and x["round"] == 2][0]
        self.assertEqual(reply["to"], [A])                                 # Muse's reply answers ChatGPT Plus
        # ping-pong: A and B @ each other every round -> capped, discussion still ends at the limit
        e = self.engine(converge_at=99, mentions={A: lambda r: "@Muse: again?", B: lambda r: "@ChatGPT Plus: again?"})
        did = e.create("Q", self.ids[:2], max_rounds=10)
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        self.assertLessEqual(e.get(did)["pairs"].get("%s>%s" % (A, B), 0), E.PAIR_LIMIT)
        self.assertLessEqual(e.view(did)["round"], 10)

    def test_E12_user_mention(self):
        A, B = self.ids[:2]
        e = self.engine(converge_at=99)
        did = e.create("Q", self.ids[:2], max_rounds=2)
        with self.assertRaises(ValueError):
            e.add_requirement(did, "@Stranger do this")                    # unknown name: nothing sent
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        e.add_requirement(did, "@Muse 请评估成本")
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        r3 = [(a, t) for a, t in self.host.sends if rnd_of(t) == 3 and "Final synthesis" not in t]
        self.assertEqual([a for a, _ in r3], [B])
        self.assertIn("[User requirement] @Muse 请评估成本", r3[0][1])
        u = [r for r in E.file_log.read_records(e.log_path) if r.get("kind") == "user_input"]
        self.assertEqual((u[0]["sender"], u[0]["targets"]), ("user", [B]))
        self.assertTrue(any(x["from"] == "user" for x in e.view(did)["stream"]))

    def test_E13_chinese(self):
        e = self.engine(converge_at=2)
        did = e.create("我们应该如何推出新产品？", self.ids[:2], max_rounds=2)
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        t = self.host.sends[0][1]
        for part in ("【发送者】Agent Relay 调度器", "【接收者】@ChatGPT Plus（总指挥）", "【消息类型】独立提案", "第1轮"):
            self.assertIn(part, t)
        self.assertIn("## 推荐方案", [t for _, t in self.host.sends][-1])
        self.assertIn("## 最终综合方案", e.export_markdown(did))
        self.assertEqual(E.parse_reply("x\n同意：先试点\n状态：已收敛")["status"], "CONVERGED")


    def test_E14_uncertain_agent_does_not_block_others(self):
        A, B = self.ids[:2]
        e = self.engine(converge_at=2, uncertain_once=[B])
        did = e.create("Q", self.ids[:2], max_rounds=3)
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "blocked")
        v = e.view(did)
        self.assertEqual(v["uncertain"], [B])
        self.assertIn("reply", v["rounds"][1][A])                   # A went on independently
        e.start(did)                                                # resume: B still unknown, nothing re-sent
        self.assertEqual(self.run_to_end(e, did), "blocked")
        self.assertEqual(sum(1 for a, _ in self.host.sends if a == B), 1)
        with self.assertRaises(ValueError):
            e.replace(did, B, self.ids[2])                          # resolve the unknown send first
        e.resolve_uncertain(did, B, True)
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        self.ledger_ok(e, did)
        self.assertEqual(sorted(a for a, t in self.host.sends if rnd_of(t) == 1), sorted([A, B]))

    def test_E15_quota_pause_replace(self):
        A, B, C = self.ids
        e = self.engine(converge_at=2, unavailable={B: lambda t: True})
        did = e.create("Q", [A, B], max_rounds=2)
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "paused")
        d = e.get(did)
        self.assertEqual((d["issues"], d["issue_detail"][B]), ({B: "unavailable"}, "agent_unavailable:quota"))
        self.assertIn("reply", e.view(did)["rounds"][1][A])
        self.assertIsNone(e.view(did)["final"])                     # never "completed" without B
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "paused")
        self.assertEqual(sum(1 for a, _ in self.host.sends if a == B), 1)   # no blind retry, no resend
        e.replace(did, B, C)
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        v = self.ledger_ok(e, did)
        self.assertEqual(sum(1 for a, _ in self.host.sends if a == B), 1)
        self.assertEqual(v["discussion"]["dropped"][B], "replaced by ChatGPT Business")
        self.assertTrue(any(x["from"] == C for x in v["stream"]))

    def test_E16_replace_synthesizer(self):
        A, B = self.ids[:2]
        e = self.engine(converge_at=2, unavailable={A: lambda t: "Final synthesis" in t})
        did = e.create("Q", [A, B], max_rounds=2, synthesizer=A)
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "paused")
        self.assertEqual(e.get(did)["issues"], {A: "unavailable"})
        rounds_before = len([1 for _, t in self.host.sends if "Final synthesis" not in t])
        e.start(did)                                                # still out of quota: not re-sent
        self.assertEqual(self.run_to_end(e, did), "paused")
        self.assertEqual(sum(1 for a, t in self.host.sends if a == A and "Final synthesis" in t), 1)
        e.set_synthesizer(did, B)
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        v = self.ledger_ok(e, did)
        self.assertEqual([x["from"] for x in v["stream"] if x["type"] == "final"], [B])
        self.assertEqual(len([1 for _, t in self.host.sends if "Final synthesis" not in t]), rounds_before)  # no re-discussion
        self.assertIn("ChatGPT Plus (总指挥) · round 2", [t for a, t in self.host.sends if a == B][-1])

    def test_E17_default_two_rounds(self):
        e = self.engine(converge_at=99)
        did = e.create("Q", self.ids[:2])
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        self.assertEqual((e.get(did)["max_rounds"], e.view(did)["round"]), (2, 2))


if __name__ == "__main__":
    unittest.main()
