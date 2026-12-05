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
"""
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

    def __init__(self, registry, converge_at=2, silent=(), uncertain_once=()):
        self.registry, self.converge_at = registry, converge_at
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
            self.reads[send_nonce] += 1
            rnd = int(text.split("| round ")[1].split(" ")[0])
            final = "Write the final integrated solution" in text
            body = ("## Recommended solution\nDo X.\n## Rationale\nBecause.\n## Main alternatives\nY.\n"
                    "## Risks and limitations\nZ.\n## Unresolved disagreements\nNone.\n## Next steps\nStart."
                    if final else "%s proposal r%d.\nAGREED: use tests\nDISAGREE: timeline\nSTATUS: %s"
                    % (a["name"], rnd, "CONVERGED" if rnd >= self.converge_at else "CONTINUE"))
            return {"envelope": {"type": "read_result", "nonce": nonce, "found": True, "content": body,
                                 "reply_to_nonce": send_nonce, "streaming": self.reads[send_nonce] == 1,
                                 "origin": origin}}
        return {"envelope": {"type": cmd["type"] + "_result", "nonce": nonce, "ok": True, "origin": origin}}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="relay-engine-")
        self.reg = Registry(self.dir, P.load())
        self.ids = [self.reg.upsert({"platform": p, "url": u, "name": n})["id"] for p, u, n in (
            ("chatgpt", "https://chatgpt.com/c/test-a", "ChatGPT Plus"),
            ("muse", "https://muse.ai/chat/test-b", "Muse"),
            ("chatgpt", "https://chatgpt.com/c/test-c", "ChatGPT Business"))]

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
        r2 = [t for a, t in self.host.sends if a == self.ids[2] and "| round 2 " in t][0]
        self.assertIn("ChatGPT Plus proposal r1", r2)
        self.assertIn("Muse proposal r1", r2)
        self.assertNotIn("ChatGPT Business proposal", r2)        # an agent never gets its own text back

    def test_E03_debate_and_review(self):
        e = self.engine(converge_at=1)
        did = e.create("Debate this", self.ids[:2], mode="debate", max_rounds=2)
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        self.assertTrue(any("Challenge the other participants" in t for _, t in self.host.sends))
        e = self.engine(converge_at=1)
        did = e.create("Review this", self.ids, mode="review", max_rounds=5)
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        v = self.ledger_ok(e, did)
        self.assertEqual(v["round"], 2)                          # review: independent + cross-review
        for a, t in self.host.sends:
            if "| round 1 " in t:
                self.assertNotIn("proposal r", t)                # independent: nobody sees others' work

    def test_E04_limits_finish_and_requirement(self):
        e = self.engine(converge_at=99)
        did = e.create("Q", self.ids[:2], max_rounds=2)
        e.add_requirement(did, "Keep the budget under 1000 EUR")
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        self.assertEqual(e.view(did)["round"], 2)                # round limit, not convergence
        self.assertTrue(all("1000 EUR" in t for a, t in self.host.sends if "| round 1 " in t))
        # finish early
        e = self.engine(converge_at=99)
        did = e.create("Q", self.ids[:2], max_rounds=9)
        e.finish(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        self.assertEqual(e.view(did)["round"], 0)
        self.assertIsNotNone(e.view(did)["final"])
        # continue a completed discussion with a new requirement: one more round + a new final
        e.add_requirement(did, "Now also cover hiring")
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        self.assertEqual(e.view(did)["round"], 1)
        self.assertTrue(e.view(did)["final_current"])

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

    def test_E06_unresponsive_agent_dropped(self):
        e = self.engine(converge_at=2, silent=[self.ids[1]])
        did = e.create("Q", self.ids, max_rounds=3, reply_timeout_s=1)
        e.start(did)
        self.assertEqual(self.run_to_end(e, did), "completed")
        d = e.get(did)
        self.assertIn(self.ids[1], d["dropped"])
        self.assertEqual(sum(1 for a, _ in self.host.sends if a == self.ids[1]), 1)   # no retries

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
        self.assertEqual(len([s for s in self.host.sends if "| round 1 " in s[1]]), 2)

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
        r1 = [a for a, t in self.host.sends if "| round 1 " in t]
        self.assertEqual(sorted(r1), sorted(self.ids[:2]))       # each round-1 message sent exactly once
        self.assertGreater(len(self.host.sends), n)

    def test_E09_context_is_latest_positions_only(self):
        e = self.engine(converge_at=99)
        did = e.create("Q", self.ids[:2], max_rounds=3)
        e.start(did)
        self.run_to_end(e, did)
        r3 = [t for a, t in self.host.sends if a == self.ids[0] and "| round 3 " in t][0]
        self.assertIn("Muse proposal r2", r3)
        self.assertNotIn("Muse proposal r1", r3)
        self.assertNotIn("ChatGPT Plus proposal", r3)
        self.assertEqual(E._cut("x" * 5000, E.EXCERPT)[-3:], "[…]")


if __name__ == "__main__":
    unittest.main()
