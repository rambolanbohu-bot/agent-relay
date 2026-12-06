"""V2 meeting router tests with a fake browser (synthetic agents; development aid only, not
real-site evidence).

M01 real-time two-way forwarding without rounds: originals with real sender and number, only
    new messages per delivery (no history resend), >= 3 forwards each way
M02 a message for a generating agent waits in its queue (shown as queued, never delivered) and
    is merged with later ones into one delivery, one header per message, in order
M03 an unknown delivery freezes only that agent; never re-sent; "it arrived" continues
M04 human broadcast reaches both; human @ reaches only the named AI
M05 host change: the new host gets the commands; a member's /final is ignored; the host's
    /final saves a versioned final outcome (not approved) and ends the meeting
M06 replace a member: history kept, the newcomer gets the intro and the originals
M07 budget: normal exchange stops; "request final" still goes to the host; continue (+N)
M08 restart while sending: the meeting is paused and that agent is uncertain (no resend)
M09 pause while an AI is generating: its reply is recorded, forwarded only after resume
M10 over-long reply: kept in full, the host is told to control length
M11 Chinese full-text search over the meeting records
M12 definitely-not-sent goes back to the queue and is retried; the chat being busy is waited for
M13 crash between the consumption and its record: blocked, Recover records it from the ledger
M14 one upload in the public chat reaches each AI separately with its own status; an unsupported
    type or a failed upload is stated in the message; a not-sent retry does not upload twice
M15 host /topic and /close; a member's /topic is ignored
M16 a 30 000-character final plan survives the ledger, restart, Recover, search and export in full
M17 a page that is not signed in is shown before anything is sent; Retry clears it
M18 ChatGPT's two-answer choice is shown and waited for, never guessed
M19 P0-01/02 (field failure): the state save fails (WinError 5) right after a reply is recorded:
    the router survives, and once saving works the reply is shown and forwarded exactly once
M20 a human message whose state save fails is in the ledger and is delivered once later
M21 restart after a lost save: the recorded reply is repaired from the ledger, no resend
R01 restore after delivery, saved URL is only a new-chat page, no verified tab: no blank chat is
    opened or reported restored, the opening task is not re-sent, the user is told
R02 one verified tab among a blank page and another private chat: bound, the saved URL follows it,
    the AI keeps "replying" (its delivered message is not sent again)
R03 two verified tabs: the user chooses; the choice is verified again
R04 the saved conversation URL opens a blank / different chat: session unavailable, never "ok"
V01 an unconfirmed delivery that the chat shows is confirmed automatically (no user, no resend)
V02 not sent only when the box still holds the text on an idle page over several checks and a hold
    time (one look is never enough): then emptied and sent again as a new delivery
V03 undecided for the whole window: only then the user is asked
V04 restart during a send: verified automatically from the chat
V05 the site emptied the box but the message never appeared (idle): the user is asked after 60 s, not 5 min
F01 the user's own draft in the message box: one attempt, then the user is told; never retried
F02 the same fill failure twice in a row stops the retries (field: 9 failed pairs)
F03 no usable send button twice: stops with its own message (never falls back to Enter)
"""
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from relay_app import meeting as MT  # noqa: E402
from relay_app import platforms as P  # noqa: E402
from relay_app.engine import file_log  # noqa: E402
from relay_app.registry import Registry  # noqa: E402
from relay_app.search import Search  # noqa: E402

ORIGIN = {"chatgpt": "https://chatgpt.com", "muse": "https://muse.ai", "claude": "https://claude.ai"}


class FakeBrowser:
    """Each agent answers its last delivery after `stream` streaming reads."""

    def __init__(self, registry, reply=None, stream=None):
        self.registry, self.reply = registry, reply or (lambda aid, text, n: "%s 的发言 %d" % (aid, n))
        self.stream = stream or {}
        self.pending, self.last, self.sends, self.opened = {}, {}, [], []
        self.uncertain_once, self.not_sent, self.busy = set(), {}, {}
        self.n = {}
        self.lock = threading.Lock()
        self.up = True

    def connected(self):
        return self.up

    def open_page(self, aid, url):
        self.opened.append((aid, url))
        return len(self.opened), url

    def unpin(self, aid):
        pass

    def page_id(self, aid, expect=None):
        return 1

    def write(self, cmd):
        self.pending[cmd["nonce"]] = cmd

    attach_fail = {}
    attached = []

    def attach(self, aid, path):
        self.attached.append((aid, os.path.basename(path)))
        return self.attach_fail.get(aid)

    def wait(self, nonce, timeout):
        cmd = self.pending.pop(nonce)
        aid = cmd["site"]
        origin = ORIGIN[self.registry.all()[aid]["platform"]]
        if cmd["type"] == "send":
            if self.busy.get(aid):
                self.busy[aid] -= 1
                return {"envelope": {"ok": False, "delivery": "not_sent", "error": "send_button_disabled_streaming"}}
            if self.not_sent.get(aid):
                self.not_sent[aid] -= 1
                return {"envelope": {"ok": False, "delivery": "not_sent", "error": "no_tab_for_site:chat_tab_not_found"}}
            with self.lock:
                self.sends.append((aid, cmd["text"]))
                self.n[aid] = self.n.get(aid, 0) + 1
                self.last[aid] = {"nonce": nonce, "text": cmd["text"], "reads": 0,
                                  "reply": self.reply(aid, cmd["text"], self.n[aid])}
            if aid in self.uncertain_once:
                self.uncertain_once.discard(aid)
                return {"envelope": {"ok": True, "delivery": "uncertain", "origin": origin}}
            return {"envelope": {"ok": True, "delivery": "message_sent", "message_id": "dom-" + nonce, "origin": origin}}
        last = self.last.get(aid)
        if not last or last["reply"] is None:
            return {"envelope": {"found": False}}
        last["reads"] += 1
        streaming = last["reads"] <= self.stream.get(aid, 0)
        return {"envelope": {"found": True, "content": last["reply"], "streaming": streaming,
                             "reply_to_nonce": last["nonce"], "origin": origin}}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="relay-m-")
        self.platforms = P.load(None)
        self.reg = Registry(self.dir, self.platforms)
        self.reg.upsert({"id": "a-gpt", "platform": "chatgpt", "url": "https://chatgpt.com/", "name": "ChatGPT"})
        self.reg.upsert({"id": "a-muse", "platform": "muse", "url": "https://muse.ai/", "name": "Muse"})
        self.reg.upsert({"id": "a-claude", "platform": "claude", "url": "https://claude.ai/new", "name": "Claude"})
        self.ms = []

    def tearDown(self):
        for m in self.ms:
            m._stop_thread()
        shutil.rmtree(self.dir, ignore_errors=True)

    def make(self, fb=None, **kw):
        M = MT.Meetings(self.dir, self.reg, self.platforms, poll_s=0.02, **kw)
        if fb is not None:
            M.set_browser(fb)
        self.ms.append(M)
        return M

    def until(self, fn, timeout=15):
        end = time.time() + timeout
        while time.time() < end:
            if fn():
                return True
            time.sleep(0.03)
        self.fail("condition not reached")

    def records(self):
        return file_log.read_records(os.path.join(self.dir, "orchestrator", "state", "discussion.jsonl"))


class Tests(Base):
    def test_m01_realtime_two_way(self):
        fb = FakeBrowser(self.reg)
        M = self.make(fb)
        mid = M.create("如何上线一款新 App？", ["a-gpt", "a-muse"], host="a-gpt", budget={"max_ai": 8, "chain": 50})
        M.start(mid)
        self.until(lambda: M.get(mid)["status"] == "budget")
        sends = fb.sends
        to_gpt = [t for a, t in sends if a == "a-gpt"]
        to_muse = [t for a, t in sends if a == "a-muse"]
        self.assertGreaterEqual(len([t for t in to_muse if "ChatGPT（主持人）" in t and "a-gpt 的发言" in t]), 3)
        self.assertGreaterEqual(len([t for t in to_gpt if "Muse（成员）" in t and "a-muse 的发言" in t]), 3)
        self.assertIn("【主持人指令】", to_gpt[0])                     # host intro once, with commands
        self.assertNotIn("【主持人指令】", to_muse[0])
        self.assertEqual(sum("【Agent Relay 会议】" in t for t in to_gpt), 1)
        for i, t in enumerate(to_muse[1:], 2):                       # only the new message, no history
            self.assertEqual(len(re.findall(r"【#\d+ ", t)), 1, t)
            self.assertIn("a-gpt 的发言 %d" % i, t)
            self.assertNotIn("a-gpt 的发言 %d" % (i - 1), t)
        v = M.view(mid)
        nos = [c["no"] for c in v["chat"]]
        self.assertEqual(nos, sorted(nos))
        self.assertEqual(len(set(t for _, t in sends)), len(sends))  # nothing sent twice
        self.assertTrue(all(st == "delivered" for c in v["chat"] for a, st in c["to"].items() if c["kind"] == "reply"
                            and c["no"] < v["chat"][-2]["no"]))
        self.assertEqual(fb.opened, [("a-gpt", "https://chatgpt.com/"), ("a-muse", "https://muse.ai/")])
        self.assertIsNotNone(v["latency"]["p95_s"])

    def test_m02_queue_while_generating_and_merge(self):
        fb = FakeBrowser(self.reg, stream={"a-muse": 10 ** 6})
        M = self.make(fb)
        mid = M.create("goal", ["a-gpt", "a-muse"], host="a-gpt", lang="en")
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-muse"]["state"] == "generating")
        no = M.say(mid, "human point A")
        self.until(lambda: M.get(mid)["agents"]["a-gpt"]["state"] == "idle" and
                   len([1 for a, _ in fb.sends if a == "a-gpt"]) == 2)
        m = M.get(mid)
        self.assertEqual(m["items"][str(no)]["to"]["a-muse"], "queued")   # never shown as delivered
        self.assertEqual(M.view(mid)["agents"]["a-muse"]["state"], "generating")
        self.until(lambda: len(M.get(mid)["queues"]["a-muse"]) == 2)
        fb.stream["a-muse"] = 0
        self.until(lambda: len([1 for a, _ in fb.sends if a == "a-muse"]) == 2)
        merged = [t for a, t in fb.sends if a == "a-muse"][1]
        heads = re.findall(r"\[#(\d+) ([^\]]+)\]", merged)
        self.assertEqual([h[1].split(" ·")[0] for h in heads], ["User", "ChatGPT (host)"])
        self.assertEqual([int(h[0]) for h in heads], sorted(int(h[0]) for h in heads))
        self.assertIn("human point A", merged)

    def test_m03_uncertain_freezes_one_agent(self):
        fb = FakeBrowser(self.reg)
        fb.uncertain_once.add("a-muse")
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-muse"]["state"] == "uncertain")
        n_muse = len([1 for a, _ in fb.sends if a == "a-muse"])
        M.say(mid, "大家好")
        self.until(lambda: len([1 for a, t in fb.sends if a == "a-gpt" and "大家好" in t]) == 1)
        time.sleep(0.3)
        self.assertEqual(len([1 for a, _ in fb.sends if a == "a-muse"]), n_muse)    # frozen, never re-sent
        self.assertEqual(M.get(mid)["status"], "running")
        M.resolve_uncertain(mid, "a-muse", True)
        self.until(lambda: any(c["from"] == "a-muse" for c in M.view(mid)["chat"]))
        self.assertEqual(len([1 for a, _ in fb.sends if a == "a-muse" and "【Agent Relay 会议】" in _]), 1)

    def test_m04_human_broadcast_and_mention(self):
        fb = FakeBrowser(self.reg, stream={"a-gpt": 10 ** 6})
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        no1 = M.say(mid, "所有人：请考虑成本")
        no2 = M.say(mid, "@Muse 请评估风险")
        m = M.get(mid)
        self.assertEqual(sorted(m["items"][str(no1)]["to"]), ["a-gpt", "a-muse"])
        self.assertEqual(list(m["items"][str(no2)]["to"]), ["a-muse"])
        self.until(lambda: any(a == "a-muse" and "请评估风险" in t for a, t in fb.sends))
        self.assertFalse(any(a == "a-gpt" and "请评估风险" in t for a, t in fb.sends))
        recs = [r for r in self.records() if r.get("kind") == "user_input"]
        self.assertEqual([r["no"] for r in recs], [no1, no2])

    def test_m05_host_change_and_final(self):
        def reply(aid, text, n):
            if "请主持人在回复第一行写 /final" in text:
                return "/final 上线方案\n## 方案\n先小范围试点。"
            if aid == "a-gpt" and n == 2:
                return "/final\n我想结束"                              # gpt is no longer host by then
            return "%s 发言 %d" % (aid, n)
        fb = FakeBrowser(self.reg, reply=reply)
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt", budget={"chain": 100, "max_ai": 100})
        M.set_host(mid, "a-muse")
        M.start(mid)
        self.until(lambda: len([1 for a, _ in fb.sends if a == "a-gpt"]) >= 2)
        self.until(lambda: any("ignored command" in e["text"] for e in M.get(mid)["events"]))
        self.assertNotEqual(M.get(mid)["status"], "ended")
        self.assertTrue(any(a == "a-muse" and "【主持人指令】" in t for a, t in fb.sends))
        M.request(mid, "final")
        self.until(lambda: M.get(mid)["status"] == "ended")
        arts = M.get(mid)["artifacts"]
        self.assertEqual([(a["kind"], a["version"], a["approved"], a["by"]) for a in arts], [("final", 1, False, "a-muse")])
        self.assertIn("先小范围试点", arts[0]["content"])
        self.assertEqual(arts[0]["title"], "上线方案")
        M.approve(mid, arts[0]["id"])
        self.assertTrue(M.get(mid)["artifacts"][0]["approved"])
        self.assertTrue(any(r.get("kind") == "artifact" for r in self.records()))

    def test_m06_replace_member_with_context(self):
        fb = FakeBrowser(self.reg)
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt", budget={"max_ai": 3})
        M.start(mid)
        self.until(lambda: M.get(mid)["status"] == "budget" and
                   all(s["state"] == "idle" for s in M.get(mid)["agents"].values()))
        M.replace(mid, "a-muse", "a-claude")
        M.extend_budget(mid, 2)
        self.until(lambda: any(a == "a-claude" for a, _ in fb.sends))
        first = next(t for a, t in fb.sends if a == "a-claude")
        self.assertIn("【Agent Relay 会议】", first)
        self.assertIn("a-muse 的发言 1", first)                         # originals of the old member kept
        self.assertIn("Claude 替换 Muse 加入会议", first)
        self.assertIn(("a-claude", "https://claude.ai/new"), fb.opened)
        self.assertIn("a-muse", M.get(mid)["former"])

    def test_m07_budget(self):
        def reply(aid, text, n):
            return "/final\n最终方案正文" if "/final" in text and "用户请求结束" in text else "%s %d" % (aid, n)
        fb = FakeBrowser(self.reg, reply=reply)
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt", budget={"max_ai": 4})
        M.start(mid)
        self.until(lambda: M.get(mid)["status"] == "budget")
        time.sleep(0.3)
        m = M.get(mid)
        self.assertEqual(m["ai_count"], 4)
        n = len(fb.sends)
        M.request(mid, "final")
        self.until(lambda: M.get(mid)["status"] == "ended")
        self.assertEqual(len(fb.sends), n + 1)
        self.assertEqual(M.get(mid)["artifacts"][0]["kind"], "final")

    def test_m07b_continue_and_chain(self):
        fb = FakeBrowser(self.reg)
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt", budget={"chain": 3, "max_ai": 100})
        M.start(mid)
        self.until(lambda: M.get(mid)["status"] == "budget")
        self.assertEqual(M.get(mid)["chain"], 3)
        M.say(mid, "继续，但请聚焦成本")                                  # human resets the chain only
        self.assertEqual(M.get(mid)["chain"], 0)
        M.extend_budget(mid)
        self.until(lambda: M.get(mid)["ai_count"] >= 5)

    def test_m08_restart_while_sending(self):
        fb = FakeBrowser(self.reg, stream={"a-gpt": 10 ** 6, "a-muse": 10 ** 6})
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-gpt"]["state"] == "generating")
        M._stop_thread()
        # simulate a crash after the send_intent of a delivery to muse, before its outcome
        nonce = "deadbeef00000001"
        M.say(mid, "x")
        m = M.get(mid)
        m["agents"]["a-muse"].update(state="sending", inflight={"nonce": nonce, "text": "T", "items": [m["next_no"] - 1]})
        M._save(m)
        file_log.send_intent(M.log_path, mid, "m-" + nonce, nonce, MT.E._sha("T"), 1, extra={"site": "a-muse"})
        M2 = self.make(fb)
        m2 = M2.get(mid)
        self.assertEqual(m2["status"], "paused")
        self.assertEqual(m2["agents"]["a-muse"]["state"], "uncertain")
        self.assertEqual(m2["agents"]["a-gpt"]["state"], "generating")
        M2.resolve_uncertain(mid, "a-muse", False)
        self.assertEqual(M2.get(mid)["agents"]["a-muse"]["state"], "idle")
        self.assertEqual(M2.get(mid)["queues"]["a-muse"][0], m["next_no"] - 1)

    def test_m09_pause_while_generating(self):
        fb = FakeBrowser(self.reg, stream={"a-gpt": 15})
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-gpt"]["state"] == "generating")
        M.pause(mid)
        self.until(lambda: any(c["from"] == "a-gpt" for c in M.view(mid)["chat"]))
        time.sleep(0.3)
        self.assertFalse(any(a == "a-muse" for a, _ in fb.sends))
        c = next(c for c in M.view(mid)["chat"] if c["from"] == "a-gpt")
        self.assertEqual(c["to"], {"a-muse": "queued"})
        M.start(mid)
        self.until(lambda: any(a == "a-muse" for a, _ in fb.sends))
        self.assertEqual(len([1 for a, _ in fb.sends if a == "a-muse"]), 1)

    def test_m10_long_reply(self):
        long = "长" * 900
        fb = FakeBrowser(self.reg, reply=lambda aid, t, n: long if aid == "a-muse" and n == 1 else "%s %d" % (aid, n))
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: len([1 for a, _ in fb.sends if a == "a-gpt"]) >= 2)
        to_host = [t for a, t in fb.sends if a == "a-gpt"][1]
        self.assertIn(long, to_host)                                 # never truncated
        self.assertIn("超过约定的 500 字", to_host)

    def test_m11_search(self):
        fb = FakeBrowser(self.reg, reply=lambda aid, t, n: "我们建议采用灰度发布策略 %d" % n)
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt", budget={"max_ai": 2})
        M.start(mid)
        self.until(lambda: M.get(mid)["status"] == "budget")
        s = Search(self.dir, M.log_path, file_log)
        hits = s.query("灰度发布")
        self.assertTrue(hits and all(h["meeting"] == mid for h in hits))
        self.assertTrue(s.query("灰度"))                              # 2 chars: LIKE fallback
        os.remove(s.path)                                            # rebuildable from the ledger
        self.assertTrue(Search(self.dir, M.log_path, file_log).query("发布策略"))

    def test_m12_not_sent_and_busy(self):
        fb = FakeBrowser(self.reg)
        fb.busy["a-gpt"] = 1
        fb.not_sent["a-muse"] = 1
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt", budget={"max_ai": 2})
        M.start(mid)
        self.until(lambda: M.get(mid)["status"] == "budget", timeout=25)
        self.assertEqual(len([1 for a, _ in fb.sends if a == "a-muse"]), 1)
        self.assertEqual(M.get(mid)["agents"]["a-muse"]["state"], "idle")

    def test_m13_recover(self):
        fb = FakeBrowser(self.reg, stream={"a-gpt": 10 ** 6})
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-gpt"]["state"] == "generating")
        M._stop_thread()
        orig = M._store_reply

        def crash(*a, **k):
            raise RuntimeError("crash")
        M._store_reply = crash
        fb.stream["a-gpt"] = 0
        try:
            M._poll(mid, "a-gpt")
        except RuntimeError:
            pass
        M._store_reply = orig
        self.assertTrue(M.blockers(mid))
        res = M.adapter.read_latest("a-gpt", mid)
        self.assertEqual(res.get("error"), "manual_recovery_required")
        done = M.recover(mid)
        self.assertEqual(len(done), 1)
        self.assertFalse(M.blockers(mid))
        c = [c for c in M.view(mid)["chat"] if c["from"] == "a-gpt"]
        self.assertEqual(len(c), 1)
        self.assertEqual(c[0]["to"], {"a-muse": "queued"})
        self.assertEqual(len([1 for a, _ in fb.sends if a == "a-gpt"]), 1)


class TestsV2B(Base):
    def test_m14_attachments(self):
        fb = FakeBrowser(self.reg, stream={"a-gpt": 10 ** 6, "a-muse": 10 ** 6})
        fb.attached, fb.attach_fail = [], {}
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-gpt"]["state"] == "generating")
        pdf = M.save_file(mid, "方案.pdf", b"%PDF-1.4 test")
        z = M.save_file(mid, "data.zip", b"PK..")
        fb.not_sent["a-muse"] = 1
        no = M.say(mid, "请看附件", files=[pdf["id"], z["id"]])
        self.until(lambda: M.get(mid)["agents"]["a-muse"]["state"] == "error")
        self.assertEqual(M.get(mid)["items"][str(no)]["fstat"]["a-muse"], {pdf["id"]: "attached", z["id"]: "unsupported"})
        self.assertEqual(M.get(mid)["agents"]["a-muse"]["issue"], "attachment_failed")   # .zip not accepted: blocked
        self.assertFalse(any(a == "a-muse" and "请看附件" in t for a, t in fb.sends))
        M.skip_files(mid, "a-muse")                                  # the user: continue without the .zip
        self.until(lambda: any(a == "a-muse" and "请看附件" in t for a, t in fb.sends))
        to_muse = next(t for a, t in fb.sends if a == "a-muse" and "请看附件" in t)
        self.assertIn("【附件】方案.pdf（已随本消息上传）", to_muse)
        self.assertIn("data.zip：未能上传给你", to_muse)
        self.assertEqual([x for x in fb.attached if x[0] == "a-muse"], [("a-muse", pdf["id"] + "_方案.pdf")])  # once

    def test_m14b_failed_attachment_blocks_message(self):
        fb = FakeBrowser(self.reg, stream={"a-gpt": 10 ** 6, "a-muse": 10 ** 6})
        fb.attached, fb.attach_fail = [], {}
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-gpt"]["state"] == "generating")
        img = M.save_file(mid, "marker.png", b"\x89PNG....")
        fb.attach_fail = {"a-muse": "file_input_not_reachable"}
        no = M.say(mid, "请看图片", files=[img["id"]])
        self.until(lambda: M.get(mid)["agents"]["a-muse"]["state"] == "error")
        st = M.get(mid)["agents"]["a-muse"]
        self.assertEqual((st["issue"], st["detail"]), ("attachment_failed", "file_input_not_reachable"))
        self.assertFalse(any(a == "a-muse" and "请看图片" in t for a, t in fb.sends))   # NOT submitted without it
        self.assertEqual(M.get(mid)["items"][str(no)]["to"]["a-muse"], "queued")
        fb.attach_fail = {}
        M.retry(mid, "a-muse")                                                         # upload again: works now
        self.until(lambda: any(a == "a-muse" and "请看图片" in t for a, t in fb.sends))
        self.assertEqual(len([1 for a, f in fb.attached if a == "a-muse"]), 2)

    def test_m14d_shown_late_is_not_uploaded_twice(self):
        fb = FakeBrowser(self.reg, stream={"a-gpt": 10 ** 6, "a-muse": 10 ** 6})
        fb.attached, fb.attach_fail = [], {"a-muse": "upload_not_shown_on_page"}
        fb.last_attach = {"a-muse": {"base": {"previews": 0, "removes": 0}}}
        checks = []
        fb.attach_recheck = lambda aid, name, base: (checks.append(aid), len(checks) >= 2)[1]
        M = self.make(fb)
        M.attach_check_every_s = 0.1
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-gpt"]["state"] == "generating")
        img = M.save_file(mid, "marker.png", b"\x89PNG....")
        no = M.say(mid, "请看图片", files=[img["id"]])
        self.until(lambda: any(a == "a-muse" and "请看图片" in t for a, t in fb.sends))   # continued by itself
        self.assertEqual(len([1 for a, f in fb.attached if a == "a-muse"]), 1)          # given to the page once
        self.assertNotEqual(M.get(mid)["agents"]["a-muse"].get("issue"), "attachment_failed")
        self.until(lambda: M.get(mid)["items"][str(no)]["fstat"]["a-muse"][img["id"]] in ("sent", "sent_unverified"))

    def test_m14c_skip_attachment(self):
        fb = FakeBrowser(self.reg, stream={"a-gpt": 10 ** 6, "a-muse": 10 ** 6})
        fb.attached, fb.attach_fail = [], {"a-muse": "upload_not_shown_on_page"}
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-gpt"]["state"] == "generating")
        img = M.save_file(mid, "marker.png", b"\x89PNG....")
        no = M.say(mid, "请看图片", files=[img["id"]])
        self.until(lambda: M.get(mid)["agents"]["a-muse"]["state"] == "error")
        M.skip_files(mid, "a-muse")
        self.until(lambda: any(a == "a-muse" and "请看图片" in t for a, t in fb.sends))
        sent = next(t for a, t in fb.sends if a == "a-muse" and "请看图片" in t)
        self.assertIn("用户选择不附带该文件继续", sent)
        self.assertEqual(M.get(mid)["items"][str(no)]["fstat"]["a-muse"][img["id"]], "skipped")

    def test_m15_topics(self):
        def reply(aid, text, n):
            if aid == "a-gpt" and n == 1:
                return "/topic 定价策略\n先讨论定价。"
            if aid == "a-muse" and n == 1:
                return "/topic 我来改议题"
            if aid == "a-gpt" and n == 2:
                return "/close\n定价议题结束。"
            return "%s %d" % (aid, n)
        fb = FakeBrowser(self.reg, reply=reply)
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt", budget={"max_ai": 4})
        M.start(mid)
        self.until(lambda: M.get(mid)["status"] == "budget")
        topics = M.get(mid)["topics"]
        self.assertEqual([(t["title"], t["status"]) for t in topics], [("定价策略", "closed")])
        self.assertTrue(any("ignored command /topic" in e["text"] for e in M.get(mid)["events"]))

    def test_m16_long_final_plan(self):
        long = "/final 完整方案\n" + "".join("第%05d段：执行细节。" % i for i in range(3000)) + "结尾标记XYZ"
        self.assertGreater(len(long), 30000)
        fb = FakeBrowser(self.reg, reply=lambda aid, t, n: long if "用户请求结束" in t else "%s %d" % (aid, n),
                         stream={"a-muse": 10 ** 6})
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-gpt"]["state"] == "generating")
        M.request(mid, "final")
        self.until(lambda: M.get(mid)["status"] == "ended")
        M._stop_thread()
        M2 = self.make(fb)                                          # restart
        art = M2.get(mid)["artifacts"][0]
        self.assertTrue(art["content"].endswith("结尾标记XYZ"))
        rec = [r for r in self.records() if r.get("kind") == "message" and r.get("status") == "received"
               and r["content"] == long]
        self.assertEqual(len(rec), 1)
        self.assertIn("结尾标记XYZ", M2.export_markdown(mid))
        self.assertTrue(Search(self.dir, M2.log_path, file_log).query("结尾标记XYZ"))
        # a long reply consumed but not recorded (crash) is recovered in full
        mid2 = M2.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        fb.stream = {"a-gpt": 10 ** 6}
        M2.start(mid2)
        self.until(lambda: M2.get(mid2)["agents"]["a-gpt"]["state"] == "generating")
        M2._stop_thread()
        fb.last["a-gpt"]["reply"] = long
        fb.stream = {}
        orig, M2._store_reply = M2._store_reply, lambda *a, **k: (_ for _ in ()).throw(RuntimeError("crash"))
        try:
            M2._poll(mid2, "a-gpt")
        except RuntimeError:
            pass
        M2._store_reply = orig
        M2.recover(mid2)
        self.assertTrue(any(c["text"] == long for c in M2.view(mid2)["chat"]))

    def test_m17_page_check(self):
        fb = FakeBrowser(self.reg)
        fb.probe = lambda aid: {"ok": True, "login": aid == "a-muse", "model": "GPT Instant"}
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        t0 = time.time()
        M.start(mid)
        self.assertLess(time.time() - t0, 5)
        st = M.get(mid)["agents"]["a-muse"]
        self.assertEqual((st["state"], st["issue"]), ("error", "page_login"))
        self.assertEqual(M.get(mid)["warnings"]["a-gpt"]["ok"], True)
        self.until(lambda: any(a == "a-gpt" for a, _ in fb.sends))
        time.sleep(0.5)
        self.assertFalse(any(a == "a-muse" for a, _ in fb.sends))
        M.retry(mid, "a-muse")
        self.until(lambda: any(a == "a-muse" for a, _ in fb.sends))

    def test_m18_choice(self):
        fb = FakeBrowser(self.reg)
        orig = fb.wait
        state = {"choice": True}

        def wait(nonce, timeout):
            cmd = fb.pending.get(nonce)
            if cmd and cmd["type"] == "read_latest" and cmd["site"] == "a-gpt" and state["choice"] and cmd["site"] in fb.last:
                fb.pending.pop(nonce)
                return {"envelope": {"ok": False, "found": False, "error": "answer_choice_required"}}
            return orig(nonce, timeout)
        fb.wait = wait
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.view(mid)["agents"]["a-gpt"]["attention"] == "choice")
        self.assertEqual(M.view(mid)["agents"]["a-gpt"]["state"], "generating")
        state["choice"] = False
        self.until(lambda: any(c["from"] == "a-gpt" for c in M.view(mid)["chat"]))
        self.assertIsNone(M.view(mid)["agents"]["a-gpt"]["attention"])


class PrecheckFake(FakeBrowser):
    def __init__(self, registry, boxes, **kw):
        super().__init__(registry, **kw)
        self.boxes, self.drafts, self.cleared = dict(boxes), [], []

    def composer_snapshot(self, aid, read_text=False):
        t = self.boxes.get(aid, "")
        from relay_app.browser import P_loose_hash
        return {"ok": True, "text_len": len(t), "loose_hash": P_loose_hash(t) if t else None,
                "text": t if read_text else None, "attachments": 0, "removes": 0}

    def composer_clear(self, aid, h, attachments=False):
        self.cleared.append(aid)
        self.boxes[aid] = ""
        return {"ok": True, "text_len": 0, "attachments": 0}


class TestsRC15(Base):
    def test_x01_new_meeting_clears_old_relay_text(self):
        from relay_app.browser import P_loose_hash
        fb = PrecheckFake(self.reg, {"a-gpt": "旧会议未发出的消息"})
        fb.drafts = [{"agent": "a-gpt", "hash": P_loose_hash("旧会议未发出的消息")}]
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.assertEqual(fb.cleared, ["a-gpt"])
        self.assertEqual(M.get(mid)["status"], "running")
        self.until(lambda: any(a == "a-gpt" for a, _ in fb.sends))
        saved = os.listdir(os.path.join(self.dir, "drafts_saved"))
        self.assertEqual(len(saved), 1)                                         # a copy was kept

    def test_x02_user_draft_blocks_start_until_confirmed(self):
        fb = PrecheckFake(self.reg, {"a-muse": "我自己的草稿"})
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        m = M.get(mid)
        self.assertEqual((m["status"], m["pause_reason"]["kind"], m["agents"]["a-muse"]["issue"]),
                         ("paused", "precheck", "composer_not_clean"))
        self.assertEqual((fb.cleared, fb.sends), ([], []))                     # nothing deleted, nothing sent
        M.clear_composer(mid, "a-muse")                                          # the user confirmed
        self.assertTrue(os.listdir(os.path.join(self.dir, "drafts_saved")))
        M.start(mid)
        self.until(lambda: any(a == "a-gpt" for a, _ in fb.sends))

    def test_x03_one_ai_error_does_not_pause_the_meeting(self):
        fb = FakeBrowser(self.reg)
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        orig = M._poll

        def poll(m_, aid):
            if aid == "a-gpt":
                raise ValueError("unreadable page answer")
            return orig(m_, aid)
        M._poll = poll
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-gpt"].get("issue") == "internal_error")
        m = M.get(mid)
        self.assertEqual((m["status"], m["agents"]["a-gpt"]["detail"]), ("running", "read_reply:ValueError"))
        self.assertTrue(M.error_log and M.error_log[-1]["frames"])
        M._poll = orig
        M.retry(mid, "a-gpt")                                                    # back to "replying" from the ledger
        self.until(lambda: any(c["from"] == "a-gpt" for c in M.view(mid)["chat"]))

    def test_x04_user_pause_vs_automatic(self):
        fb = FakeBrowser(self.reg, stream={"a-gpt": 10 ** 6})
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        M.pause(mid)
        self.assertEqual(M.view(mid)["pause_reason"]["kind"], "user")
        M.start(mid)
        fb.up = False
        self.until(lambda: M.get(mid)["status"] == "paused")
        self.assertEqual(M.view(mid)["pause_reason"]["kind"], "disconnected")

    def test_x05_attachment_only_to_the_named_ai(self):
        fb = FakeBrowser(self.reg, stream={"a-gpt": 10 ** 6, "a-muse": 10 ** 6})
        fb.attached, fb.attach_fail = [], {}
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-gpt"]["state"] == "generating")
        img = M.save_file(mid, "marker.png", b"\x89PNG....")
        self.assertEqual({a: c["action"] for a, c in img["compat"].items()}, {"a-gpt": "send", "a-muse": "send"})
        no = M.say(mid, "大家看看", files=[{"id": img["id"], "targets": ["a-muse"]}])
        self.until(lambda: any(a == "a-muse" and "大家看看" in t for a, t in fb.sends))
        self.assertEqual([a for a, f in fb.attached], ["a-muse"])
        it = M.get(mid)["items"][str(no)]
        self.assertEqual((it["fstat"]["a-gpt"], list(it["fstat"]["a-muse"])), ({}, [img["id"]]))
        fb.stream["a-gpt"] = 0
        self.until(lambda: any(a == "a-gpt" and "大家看看" in t for a, t in fb.sends))
        to_gpt = next(t for a, t in fb.sends if a == "a-gpt" and "大家看看" in t)
        self.assertNotIn("marker.png", to_gpt)                                   # no file and no note for ChatGPT

    def test_x06_rejected_before_upload(self):
        from relay_app import platforms as P
        self.assertEqual(P.compat("muse", "a.docx", 10)["reason"], "unsupported_type")
        self.assertEqual(P.compat("chatgpt", "a.png", 21 * 1024 * 1024)["reason"], "too_large")
        self.assertEqual(P.compat("chatgpt", "a.avif", 10)["action"], "convert")
        fb = FakeBrowser(self.reg, stream={"a-gpt": 10 ** 6, "a-muse": 10 ** 6})
        fb.attached, fb.attach_fail = [], {}
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-gpt"]["state"] == "generating")
        doc = M.save_file(mid, "plan.docx", b"PK\x03\x04 docx")
        M.say(mid, "附件", files=[doc["id"]])
        self.until(lambda: M.get(mid)["agents"]["a-muse"].get("issue") == "attachment_failed")
        self.assertEqual(M.get(mid)["agents"]["a-muse"]["detail"], "unsupported_type")
        self.assertEqual(fb.attached, [])                                       # never uploaded to Muse
        with self.assertRaises(MT.UserError):
            M.save_file(mid, "big.png", b"\x89PNG" + b"0" * (20 * 1024 * 1024))


class WinError5(PermissionError):
    winerror = 5


class TestsP0(Base):
    def _break_saves(self, M, when):
        """Make state saves fail (like WinError 5 on Windows) while when() is true."""
        real = MT.storage.write_json

        def flaky(path, obj, indent=1):
            if when():
                raise MT.storage.StorageError("could not save: [WinError 5] Access is denied")
            return real(path, obj, indent)
        return mock.patch.object(MT.storage, "write_json", flaky)

    def test_m19_reply_survives_failed_save(self):
        fb = FakeBrowser(self.reg, stream={"a-gpt": 3, "a-muse": 10 ** 6})
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-gpt"]["state"] == "generating")
        broken = {"on": False}
        orig = M._record

        def record(rec):                                   # saves break right after the reply is recorded
            out = orig(rec)
            if rec.get("kind") == "message" and rec.get("status") == "received":
                broken["on"] = True
            return out
        M._record = record
        with self._break_saves(M, lambda: broken["on"]):
            self.until(lambda: broken["on"])
            time.sleep(0.5)
            self.assertEqual(M.get(mid)["ai_count"], 0)    # the failure mode seen on Windows
            self.assertIsNotNone(M.storage_error)
            self.assertTrue(M._thread and M._thread.is_alive())   # the router did not die
            broken["on"] = False
        self.until(lambda: M.get(mid)["ai_count"] == 1)
        self.until(lambda: any(a == "a-muse" for a, _ in fb.sends))
        time.sleep(0.5)
        self.assertEqual(len([1 for a, _ in fb.sends if a == "a-gpt"]), 1)     # never re-sent
        self.assertEqual(len([1 for a, t in fb.sends if a == "a-muse" and "a-gpt 的发言 1" in t]), 1)
        nos = [c["no"] for c in M.view(mid)["chat"]]
        self.assertEqual(len(nos), len(set(nos)))

    def test_m20_human_message_failed_save(self):
        fb = FakeBrowser(self.reg, stream={"a-gpt": 10 ** 6, "a-muse": 10 ** 6})
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-gpt"]["state"] == "generating")
        broken = {"on": True}
        with self._break_saves(M, lambda: broken["on"]):
            no = M.say(mid, "请注意预算")
        self.assertTrue(any(r.get("kind") == "user_input" and r["no"] == no for r in self.records()))
        self.until(lambda: str(no) in M.get(mid)["items"])
        self.until(lambda: any(a == "a-muse" and "请注意预算" in t for a, t in fb.sends))
        time.sleep(0.4)
        self.assertEqual(len([1 for a, t in fb.sends if a == "a-muse" and "请注意预算" in t]), 1)

    def test_m21_restart_repairs(self):
        fb = FakeBrowser(self.reg, stream={"a-gpt": 10 ** 6})
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-gpt"]["state"] == "generating")
        M._stop_thread()
        fb.stream = {}
        with self._break_saves(M, lambda: True):
            try:
                M._poll(mid, "a-gpt")                      # reply recorded, state save lost; process "dies"
            except OSError:
                pass
        self.assertEqual(M.get(mid)["ai_count"], 0)
        M2 = self.make(fb)
        m = M2.get(mid)
        self.assertEqual((m["ai_count"], m["status"]), (1, "paused"))
        self.assertTrue(any(c["from"] == "a-gpt" and c["to"] == {"a-muse": "queued"} for c in M2.view(mid)["chat"]))
        M2.start(mid)
        self.until(lambda: any(a == "a-muse" for a, _ in fb.sends))
        self.assertEqual(len([1 for a, _ in fb.sends if a == "a-gpt"]), 1)


class SessionFake(FakeBrowser):
    """Tabs with a first / last user message; identify() mirrors browser.identify."""

    def __init__(self, registry, tabs, **kw):
        super().__init__(registry, **kw)
        self.tabs = dict(tabs)                       # pid -> (url, first, last)
        self.pins, self.opened = {}, []

    def pages(self):
        return [(p, t[0]) for p, t in self.tabs.items()]

    def open_page(self, aid, url):
        pid = max(self.tabs or {0: 0}) + 1
        self.tabs[pid] = (url, None, None)          # a page that loads blank
        self.opened.append((aid, url))
        self.pins[aid] = pid
        return pid, url

    def unpin(self, aid):
        self.pins.pop(aid, None)

    def identify(self, aid, pid, first, last, n=None):
        url, f, l = self.tabs.get(pid, (None, None, None))
        site = self.registry.all()[aid]["url"].split("/")[2]
        if not url or url.split("/")[2] != site:
            return False, "other_site"
        if f is None:
            return False, "empty_chat"
        return (f == first and l == last), ("verified" if f == first and l == last else "first_message_differs")

    def candidates(self, aid, first, last, n=None):
        out = []
        for pid, (url, f, l) in self.tabs.items():
            if pid in {p for a, p in self.pins.items() if a != aid}:
                continue
            ok, why = self.identify(aid, pid, first, last)
            if why != "other_site":
                out.append({"page": pid, "path": "/" + url.split("/", 3)[-1], "url": url, "ok": ok, "reason": why})
        return out

    def bind_verified(self, aid, pid, first, last, n=None):
        from relay_app.browser import Refused
        if not self.identify(aid, pid, first, last)[0]:
            raise Refused("session_not_verified")
        self.pins[aid] = pid
        return self.tabs[pid][0]


class TestsSession(Base):
    def delivered_meeting(self):
        """The field case: the opening task was delivered to the host; it is still 'replying';
        Agent Relay then restarted."""
        fb = FakeBrowser(self.reg, stream={"a-gpt": 10 ** 6})
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-gpt"]["state"] == "generating")
        M._stop_thread()
        opening = next(t for a, t in fb.sends if a == "a-gpt")
        return mid, opening

    def restart(self, tabs):
        fb = SessionFake(self.reg, tabs, stream={"a-gpt": 10 ** 6, "a-muse": 10 ** 6})
        M = self.make(fb)
        return M, fb

    def test_r01_no_blank_chat(self):
        mid, opening = self.delivered_meeting()
        M, fb = self.restart({1: ("https://chatgpt.com/", None, None),
                              2: ("https://chatgpt.com/c/private", "my own chat", "my own chat")})
        M.start(mid)
        st = M.get(mid)["agents"]["a-gpt"]
        self.assertEqual((st["state"], st["issue"], st["detail"]), ("error", "session_unavailable", "new_chat_url_only"))
        self.assertNotIn("a-gpt", [a for a, _ in fb.opened])         # no blank ChatGPT chat opened
        self.assertNotEqual(M.get(mid)["sessions"]["a-gpt"]["state"], "verified")
        time.sleep(0.4)
        self.assertFalse(any(a == "a-gpt" for a, _ in fb.sends))     # the opening task is not re-sent
        self.assertNotIn("a-gpt", fb.pins)                           # the private chat is not bound

    def test_r02_one_verified_tab(self):
        mid, opening = self.delivered_meeting()
        M, fb = self.restart({1: ("https://chatgpt.com/", None, None),
                              2: ("https://chatgpt.com/c/private", "my own chat", "my own chat"),
                              3: ("https://chatgpt.com/c/real-1", opening, opening)})
        M.start(mid)
        m = M.get(mid)
        self.assertEqual(m["bindings"]["a-gpt"], "https://chatgpt.com/c/real-1")
        self.assertEqual((m["agents"]["a-gpt"]["state"], m["sessions"]["a-gpt"]["state"]), ("generating", "verified"))
        self.assertEqual(fb.pins["a-gpt"], 3)
        time.sleep(0.4)
        self.assertFalse(any(a == "a-gpt" for a, _ in fb.sends))
        fb.stream["a-gpt"] = 0                                        # the reply completes: forwarded to Muse
        fb.last["a-gpt"] = {"nonce": [r for r in self.records() if r.get("kind") == "send_intent"][-1]["nonce"],
                            "text": opening, "reads": 0, "reply": "主持人开场"}
        self.until(lambda: any(a == "a-muse" and "主持人开场" in t for a, t in fb.sends))

    def test_r03_choose(self):
        mid, opening = self.delivered_meeting()
        M, fb = self.restart({3: ("https://chatgpt.com/c/a", opening, opening), 4: ("https://chatgpt.com/c/b", opening, opening)})
        M.start(mid)
        st = M.get(mid)["agents"]["a-gpt"]
        self.assertEqual(st["issue"], "session_choose")
        self.assertEqual(sorted(c["page"] for c in M.get(mid)["sessions"]["a-gpt"]["candidates"]), [3, 4])
        M.bind_tab(mid, "a-gpt", 4)
        m = M.get(mid)
        self.assertEqual((m["bindings"]["a-gpt"], m["agents"]["a-gpt"]["state"]), ("https://chatgpt.com/c/b", "generating"))

    def test_r04_saved_url_opens_blank(self):
        mid, opening = self.delivered_meeting()
        M, fb = self.restart({})
        M.session_wait_s = 2
        x = M.get(mid)
        x["bindings"]["a-gpt"] = "https://chatgpt.com/c/gone"
        M._save(x)
        M.start(mid)
        st = M.get(mid)["agents"]["a-gpt"]
        self.assertEqual((st["state"], st["issue"]), ("error", "session_unavailable"))
        self.assertIn(("a-gpt", "https://chatgpt.com/c/gone"), fb.opened)
        self.assertEqual(M.get(mid)["sessions"]["a-gpt"]["state"], "unavailable")


class VerifyFake(FakeBrowser):
    def __init__(self, registry, verdicts, **kw):
        super().__init__(registry, **kw)
        self.verdicts, self.cleared, self.checks = verdicts, [], []

    def verify_delivery(self, aid, text, before=None):
        self.checks.append((aid, before))
        v = self.verdicts.get(aid)
        return v(text) if callable(v) else (v, {"match": "exact"} if v == "sent" else {"composer_holds_text": True})

    def clear_composer(self, aid, text):
        self.cleared.append(aid)
        return True


class TestsVerify(Base):
    def test_v01_auto_confirmed(self):
        fb = VerifyFake(self.reg, {"a-gpt": "sent"})
        fb.uncertain_once.add("a-gpt")
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: any(a == "a-muse" for a, _ in fb.sends))      # reply read and forwarded
        self.assertEqual(len([1 for a, _ in fb.sends if a == "a-gpt"]), 1)
        recs = self.records()
        rec = [r for r in recs if r.get("kind") == "send_reconciled"]
        self.assertEqual((rec[0]["status"], rec[0]["reason"]), ("sent", "verified automatically in the chat"))
        self.assertFalse(any(e["text"] == "uncertain" and e.get("show") for e in M.get(mid)["events"]))

    def test_v02_proven_not_sent(self):
        fb = VerifyFake(self.reg, {"a-gpt": "not_sent_candidate"})
        fb.uncertain_once.add("a-gpt")
        M = self.make(fb)
        M.verify_every_s, M.not_sent_hold_s, M.not_sent_checks = 0.05, 0.5, 4
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: len([1 for a, _ in fb.sends if a == "a-gpt"]) == 2)
        self.assertEqual(fb.cleared, ["a-gpt"])
        self.assertGreaterEqual(len(fb.checks), 4)                     # several looks, not one
        rec = [r for r in self.records() if r.get("kind") == "send_reconciled"]
        self.assertEqual(rec[0]["status"], "failed")
        self.until(lambda: any(a == "a-muse" for a, _ in fb.sends))

    def test_v03_user_asked_only_after_window(self):
        fb = VerifyFake(self.reg, {"a-gpt": None})
        fb.uncertain_once.add("a-gpt")
        M = self.make(fb)
        M.auto_verify_s, M.verify_every_s = 1.0, 0.1
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.view(mid)["agents"]["a-gpt"]["state"] == "verifying")
        self.until(lambda: M.view(mid)["agents"]["a-gpt"]["state"] == "uncertain")
        self.assertGreater(len(fb.checks), 3)
        self.assertEqual(len([1 for a, _ in fb.sends if a == "a-gpt"]), 1)              # never re-sent
        self.assertTrue(any(e["text"] == "uncertain" and e.get("show") for e in M.get(mid)["events"]))

    def test_v05_box_emptied_but_message_missing(self):
        fb = VerifyFake(self.reg, {"a-gpt": lambda t: (None, "no_new_user_turn_composer_empty_idle")})
        fb.uncertain_once.add("a-gpt")
        M = self.make(fb)
        M.verify_every_s, M.submitted_no_turn_s = 0.05, 0.4
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.view(mid)["agents"]["a-gpt"]["state"] == "uncertain")
        st = M.view(mid)["agents"]["a-gpt"]
        self.assertEqual(st["detail"], "submitted_no_turn")                       # asked early, with the reason
        self.assertEqual(len([1 for a, _ in fb.sends if a == "a-gpt"]), 1)        # never re-sent
        M.resolve_uncertain(mid, "a-gpt", False)                                  # the user: it did not appear
        self.until(lambda: len([1 for a, _ in fb.sends if a == "a-gpt"]) == 2)    # then sent again, once

    def test_v04_restart_during_send(self):
        fb = FakeBrowser(self.reg, stream={"a-gpt": 10 ** 6, "a-muse": 10 ** 6})
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-gpt"]["state"] == "generating")
        M._stop_thread()
        nonce = "deadbeef00000002"
        M.say(mid, "x")
        m = M.get(mid)
        m["agents"]["a-muse"].update(state="sending", inflight={"nonce": nonce, "text": "T", "items": [m["next_no"] - 1]})
        M._save(m)
        file_log.send_intent(M.log_path, mid, "m-" + nonce, nonce, MT.E._sha("T"), 1, extra={"site": "a-muse"})
        fb2 = VerifyFake(self.reg, {"a-muse": "sent"}, stream={"a-gpt": 10 ** 6, "a-muse": 10 ** 6})
        M2 = self.make(fb2)
        self.assertEqual(M2.view(mid)["agents"]["a-muse"]["state"], "verifying")
        M2.start(mid)
        self.until(lambda: M2.get(mid)["agents"]["a-muse"]["state"] == "generating")
        self.assertEqual(fb2.checks[0], ("a-muse", None))
        self.assertFalse(any(a == "a-muse" for a, _ in fb2.sends))


class FillFake(FakeBrowser):
    def __init__(self, registry, fill, **kw):
        super().__init__(registry, **kw)
        self.fill, self.last_fill, self.attempts = dict(fill), {}, []

    def wait(self, nonce, timeout):
        cmd = self.pending.get(nonce)
        if cmd and cmd["type"] == "send" and cmd["site"] in self.fill:
            self.pending.pop(nonce)
            err = self.fill[cmd["site"]]
            self.attempts.append(cmd["site"])
            self.last_fill[cmd["site"]] = {"nonce": nonce, "error": err}
            code = "composer_has_other_text" if err == "composer_has_other_text" else "composer_input_not_accepted"
            return {"envelope": {"ok": False, "delivery": "not_sent", "error": code}}
        return super().wait(nonce, timeout)


class TestsFill(Base):
    def test_f01_user_draft(self):
        fb = FillFake(self.reg, {"a-gpt": "composer_has_other_text"})
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-gpt"]["state"] == "error")
        time.sleep(0.5)
        st = M.get(mid)["agents"]["a-gpt"]
        self.assertEqual((st["issue"], fb.attempts), ("composer_has_other_text", ["a-gpt"]))

    def test_f02_same_failure_stops(self):
        fb = FillFake(self.reg, {"a-gpt": "composer_fill_mismatch"})
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-gpt"]["state"] == "error", timeout=20)
        st = M.get(mid)["agents"]["a-gpt"]
        self.assertEqual((st["issue"], st["detail"], len(fb.attempts)), ("fill_failed", "composer_fill_mismatch", 2))
        self.assertEqual(M.get(mid)["queues"]["a-gpt"], [1])          # still queued, nothing lost

    def test_f03_no_send_button_twice(self):
        fb = FillFake(self.reg, {"a-gpt": "send_button_missing"})
        M = self.make(fb)
        mid = M.create("目标", ["a-gpt", "a-muse"], host="a-gpt")
        M.start(mid)
        self.until(lambda: M.get(mid)["agents"]["a-gpt"]["state"] == "error", timeout=20)
        st = M.get(mid)["agents"]["a-gpt"]
        self.assertEqual((st["issue"], len(fb.attempts)), ("send_button_missing", 2))


if __name__ == "__main__":
    unittest.main()
