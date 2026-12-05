#!/usr/bin/env python3
"""RC15 candidate 7: a final reply is consumed once, even under concurrency.

Audit finding on candidate 6: Adapter.read_latest() checked "already consumed"
by reading the ledger without a lock and recorded the consumption later, so
concurrent readers all received the same final reply. Candidate 7 holds the
ledger's transaction lock (<ledger>.tx.lock) from the check through the durable
consumption record, and while send() writes a new send_intent.

Real spawned processes on a temporary skill root. Synchronisation is
deterministic: multiprocessing barriers/events placed right after the
consumption check (no busy-waiting on the clock); every join, queue read and
barrier wait is bounded. The native host round trip is stubbed (_wait_outbox
returns the reply); the ledger, locks and adapter code are real.

    K01 concurrent readers of one final reply -> exactly one gets it
    K02 consumption racing a newer send_intent -> never consumed after the
        transaction stopped being the latest; a read after it is refused
    K03 consumption record cannot be written -> no content returned
    K04 transaction lock timeout -> no content; send records nothing, not_sent
    K05 crash after consumption, before the next send -> consumed once, nothing
        sent or advanced on restart
    K06 file_log.verify detects a duplicate final consumption
    K07 streaming reads, project/site isolation, ChatGPT <-> Muse alternation
    K08 a reply with a wrong content hash is refused, consumes nothing; the valid
        reply afterwards is consumed exactly once
    K09 the REAL Adapter.send() racing a consumption takes the same lock
    K10 a consumption record torn by a crash mid-write: no content, ledger reported
        unreadable, nothing advanced
    K11 orchestrator (run.py Runner.advance) after a crash between consumption and
        the next send: no duplicate round, no automatic resend; advance stops for
        manual recovery instead of waiting silently

ADAPTER_SOURCE=<adapter.py> runs the tests against another adapter. The
PositiveControl class (candidate 6 from its ZIP) and the Mutation class (lock
removed) use it and require K01/K02 to FAIL. Synthetic data only.
"""
import importlib.util
import json
import multiprocessing as mp
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
ADAPTER_SOURCE = os.environ.get("ADAPTER_SOURCE") or os.path.join(PKG, "transport", "adapter.py")
C6_ZIP = os.path.join(PKG, "candidate", "rc15", "rc15-candidate-6-5cd8cf5.zip")
CTX = mp.get_context("spawn")   # same behaviour on Windows and Linux
WAIT = 30                       # upper bound for every barrier / join / queue read (s)
STAGE = 2.0                     # how long a process waits for a partner that a correct lock keeps out (s)
ORIGINS = {"chatgpt": "https://chatgpt.com", "muse": "https://muse.ai"}


def make_root(adapter_src):
    root = tempfile.mkdtemp(prefix="c7-consume-")
    os.makedirs(os.path.join(root, "transport"))
    os.makedirs(os.path.join(root, "orchestrator"))
    shutil.copyfile(adapter_src, os.path.join(root, "transport", "adapter.py"))
    for n in ("file_log.py", "locking.py"):
        shutil.copyfile(os.path.join(PKG, "orchestrator", n), os.path.join(root, "orchestrator", n))
    return root


def load(root):
    spec = importlib.util.spec_from_file_location("adapter_c7_%d" % os.getpid(),
                                                  os.path.join(root, "transport", "adapter.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def adapter(root, reply_to, site="chatgpt", content="SYNTH-FINAL-REPLY", streaming=False):
    mod = load(root)
    ad = mod.Adapter(root)
    ad.native_host_connected = lambda: True
    ad._write_command = lambda cmd: None
    rec = {"direction": "extension_to_coordinator",
           "envelope": {"type": "read_result", "found": True, "content": content, "reply_to_nonce": reply_to,
                        "streaming": streaming, "origin": ORIGINS[site]}}
    ad._wait_outbox = lambda nonce, timeout: rec
    return mod, ad


def sent(mod, ad, nonce, site="chatgpt", project="P-K"):
    mod.file_log.send_intent(ad.log_path, project, "m-" + nonce, nonce, "0" * 64, 10, extra={"site": site})
    mod.file_log.send_confirm(ad.log_path, "m-" + nonce, "sent")


def after_check(ad, hook):
    """Run hook() right after the consumption check returned (inside the lock in candidate 7)."""
    orig = ad._reply_refusal

    def wrapped(*a, **k):
        r = orig(*a, **k)
        hook()
        return r
    ad._reply_refusal = wrapped


def finals(mod, ad, reply_to):
    return [r for r in mod.file_log.read_records(ad.log_path) if r.get("kind") == "adapter_op"
            and r.get("status") == "ok" and r.get("detail") == "final:" + reply_to]


# --- worker processes (top level: importable by spawn) ------------------------------
def reader_worker(root, start, checked, q):
    _, ad = adapter(root, "s-k")

    def hook():
        try:
            checked.wait(STAGE)          # all readers past the check at once (only without the lock)
        except Exception:
            pass                         # a correct lock keeps the others out: barrier breaks, go on
    after_check(ad, hook)
    start.wait(WAIT)
    r = ad.read_latest("chatgpt", "P-K")
    q.put(bool(r.get("ok") and r.get("found") and "content" in r))


def checking_reader_worker(root, reader_checked, intent_written, q):
    _, ad = adapter(root, "s-k1")

    def hook():
        reader_checked.set()
        intent_written.wait(STAGE)       # a newer send_intent appears now (only without the lock)
    after_check(ad, hook)
    r = ad.read_latest("chatgpt", "P-K")
    q.put(("reader", bool(r.get("found"))))


def new_send_worker(root, reader_checked, intent_written, q):
    mod, ad = adapter(root, "s-k1")
    reader_checked.wait(WAIT)
    with ad._tx_lock() if hasattr(ad, "_tx_lock") else _Null():
        mod.file_log.send_intent(ad.log_path, "P-K", "m-s-k2", "s-k2", "0" * 64, 10, extra={"site": "chatgpt"})
    intent_written.set()
    q.put(("sender", True))


def lock_holder_worker(root, held, release):
    mod, ad = adapter(root, "s-k")
    with ad._tx_lock():
        held.set()
        release.wait(WAIT)


def crash_after_consume_worker(root):
    mod, ad = adapter(root, "s-k")
    real = mod.file_log.append_record

    def append_then_die(path, record):
        out = real(path, record)
        if str(record.get("detail", "")).startswith("final:"):
            os._exit(9)                  # crash: consumed, nothing returned, nothing advanced
        return out
    mod.file_log.append_record = append_then_die
    ad.read_latest("chatgpt", "P-K")


def real_send_worker(root, reader_checked, intent_written, q):
    mod, ad = adapter(root, "s-k1")
    ad._wait_outbox = lambda nonce, timeout: {"direction": "extension_to_coordinator", "envelope": {
        "type": "send_result", "nonce": nonce, "ok": True, "delivery": "message_sent", "message_id": "dom-k9",
        "origin": "https://chatgpt.com"}}
    reader_checked.wait(WAIT)
    r = ad.send("chatgpt", "RC15-K09", "P-K", nonce="s-k2")    # production path, no test lock
    intent_written.set()
    q.put(("sender", bool(r.get("ok"))))


def torn_write_worker(root):
    mod, ad = adapter(root, "s-k")
    real = mod.file_log.append_record

    def torn(path, record):
        if str(record.get("detail", "")).startswith("final:"):
            line = json.dumps(dict(record, seq=99, ts="x"))
            with open(path, "a", encoding="utf-8") as f:
                f.write(line[: len(line) // 2])        # half a record, no newline
                f.flush()
                os.fsync(f.fileno())
            os._exit(9)
        return real(path, record)
    mod.file_log.append_record = torn
    ad.read_latest("chatgpt", "P-K")


def _runner(root):
    """run.py Runner in native_host mode with the host round trip stubbed: a send is
    confirmed; a read returns the final reply to the project's latest send."""
    sys.path.insert(0, os.path.join(root, "orchestrator"))
    spec = importlib.util.spec_from_file_location("run_c7_%d" % os.getpid(), os.path.join(root, "orchestrator", "run.py"))
    run = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run)
    r = run.Runner(root, mode="native_host")
    ad = r.adapter
    ad.native_host_connected = lambda: True
    ad._write_command = lambda cmd: None

    def wait(nonce, timeout):
        intents = [x for x in run.file_log.read_records(ad.log_path) if x.get("kind") == "send_intent"]
        if intents and intents[-1]["nonce"] == nonce:
            return {"direction": "extension_to_coordinator", "envelope": {
                "type": "send_result", "nonce": nonce, "ok": True, "delivery": "message_sent",
                "message_id": "dom-" + nonce, "origin": "https://chatgpt.com"}}
        return {"direction": "extension_to_coordinator", "envelope": {
            "type": "read_result", "nonce": nonce, "found": True, "content": "SYNTH-ROUND-REPLY",
            "reply_to_nonce": intents[-1]["nonce"], "streaming": False, "origin": "https://chatgpt.com"}}
    ad._wait_outbox = wait
    return run, r


def orchestrator_crash_worker(root):
    import io
    import contextlib
    run, r = _runner(root)
    real = run.file_log.append_record

    def die_after_final(path, record):
        out = real(path, record)
        if str(record.get("detail", "")).startswith("final:"):
            os._exit(9)
        return out
    run.file_log.append_record = die_after_final
    with contextlib.redirect_stdout(io.StringIO()):
        r.advance("P-K11")


class _Null:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def run_procs(procs):
    for p in procs:
        p.start()
    for p in procs:
        p.join(WAIT)
    for p in procs:
        if p.is_alive():
            p.terminate()
            p.join(5)
            raise AssertionError("worker did not finish within %ss" % WAIT)


def drain(q, n):
    return [q.get(timeout=WAIT) for _ in range(n)]


class ConsumptionRaceTests(unittest.TestCase):
    def setUp(self):
        self.root = make_root(ADAPTER_SOURCE)
        self.mod, self.ad = adapter(self.root, "s-k")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_K01_concurrent_readers_get_one_final_reply(self):
        sent(self.mod, self.ad, "s-k")
        n = 4
        start, checked, q = CTX.Barrier(n), CTX.Barrier(n), CTX.Queue()
        run_procs([CTX.Process(target=reader_worker, args=(self.root, start, checked, q)) for _ in range(n)])
        got = drain(q, n)
        self.assertEqual(sum(got), 1, "readers that received the final reply: %d of %d" % (sum(got), n))
        self.assertEqual(len(finals(self.mod, self.ad, "s-k")), 1)
        self.assertTrue(self.mod.file_log.verify_log(self.ad.log_path)["ok"])

    def test_K02_consumption_never_follows_a_newer_send_intent(self):
        sent(self.mod, self.ad, "s-k1")
        reader_checked, intent_written, q = CTX.Event(), CTX.Event(), CTX.Queue()
        run_procs([CTX.Process(target=checking_reader_worker, args=(self.root, reader_checked, intent_written, q)),
                   CTX.Process(target=new_send_worker, args=(self.root, reader_checked, intent_written, q))])
        drain(q, 2)
        recs = self.mod.file_log.read_records(self.ad.log_path)
        intent = next(r["seq"] for r in recs if r.get("kind") == "send_intent" and r.get("nonce") == "s-k2")
        for f in finals(self.mod, self.ad, "s-k1"):
            self.assertLess(f["seq"], intent, "s-k1 consumed after the newer transaction s-k2 began")
        # and once s-k2 exists, a reply to s-k1 is refused
        _, ad = adapter(self.root, "s-k1", content="SYNTH-STALE")
        r = ad.read_latest("chatgpt", "P-K")
        self.assertFalse(r.get("found"), r)
        self.assertNotIn("content", r)

    def test_K03_failed_consumption_record_returns_no_content(self):
        sent(self.mod, self.ad, "s-k")
        real = self.mod.file_log.append_record

        def fail_final(path, record):
            if str(record.get("detail", "")).startswith("final:"):
                raise OSError("disk full (test)")
            return real(path, record)
        self.mod.file_log.append_record = fail_final      # shared module: restored below
        try:
            r = self.ad.read_latest("chatgpt", "P-K")
        finally:
            self.mod.file_log.append_record = real
        self.assertEqual((r.get("ok"), r.get("found")), (False, None), r)
        self.assertNotIn("content", r)
        self.assertEqual(finals(self.mod, self.ad, "s-k"), [])

    def test_K04_lock_timeout_returns_no_content_and_sends_nothing(self):
        sent(self.mod, self.ad, "s-k")
        self.mod.TX_LOCK_TIMEOUT = 0.5
        held, release = CTX.Event(), CTX.Event()
        holder = CTX.Process(target=lock_holder_worker, args=(self.root, held, release))
        holder.start()
        try:
            self.assertTrue(held.wait(WAIT))
            r = self.ad.read_latest("chatgpt", "P-K")
            self.assertEqual(r.get("error"), "transaction_lock_timeout", r)
            self.assertNotIn("content", r)
            s = self.ad.send("chatgpt", "RC15-K04", "P-K")
            self.assertEqual((s.get("ok"), s.get("delivery"), s.get("error")),
                             (False, "not_sent", "transaction_lock_timeout"), s)
            intents = [x for x in self.mod.file_log.read_records(self.ad.log_path) if x.get("kind") == "send_intent"]
            self.assertEqual([x["nonce"] for x in intents], ["s-k"])
        finally:
            release.set()
            holder.join(WAIT)
        self.assertEqual(finals(self.mod, self.ad, "s-k"), [])

    def test_K05_crash_after_consumption_consumes_once_and_sends_nothing(self):
        sent(self.mod, self.ad, "s-k")
        p = CTX.Process(target=crash_after_consume_worker, args=(self.root,))
        run_procs([p])
        self.assertEqual(p.exitcode, 9)
        _, ad = adapter(self.root, "s-k")                     # restart
        r = ad.read_latest("chatgpt", "P-K")
        self.assertEqual((r.get("ok"), r.get("found"), r.get("reason")), (True, False, "reply_already_consumed"))
        recs = self.mod.file_log.read_records(self.ad.log_path)
        self.assertEqual(len(finals(self.mod, self.ad, "s-k")), 1)
        self.assertEqual([x["nonce"] for x in recs if x.get("kind") == "send_intent"], ["s-k"])   # nothing resent
        self.assertFalse([x for x in recs if x.get("kind") == "message"])                         # nothing advanced
        self.assertTrue(self.mod.file_log.verify_log(self.ad.log_path)["ok"])

    def test_K06_verify_detects_a_duplicate_final_consumption(self):
        sent(self.mod, self.ad, "s-k")
        self.assertTrue(self.ad.read_latest("chatgpt", "P-K").get("found"))
        self.assertTrue(self.mod.file_log.verify_log(self.ad.log_path)["ok"])
        self.mod.file_log.append_record(self.ad.log_path, {"kind": "adapter_op", "project_id": "P-K", "op": "read_latest",
                                                           "nonce": "forged-second-read", "status": "ok",
                                                           "detail": "final:s-k"})
        v = self.mod.file_log.verify_log(self.ad.log_path)
        self.assertFalse(v["ok"])
        self.assertIn("duplicate_final_consumption", [p["problem"] for p in v["problems"]])

    def test_K07_streaming_isolation_and_alternation(self):
        for i, site in enumerate(("chatgpt", "muse", "chatgpt", "muse")):
            n = "s-k7-%d" % i
            sent(self.mod, self.ad, n, site)
            _, ad = adapter(self.root, n, site, "SYNTH-PART-%d" % i, streaming=True)
            self.assertTrue(ad.read_latest(site, "P-K").get("found"))          # streaming: not consumed
            self.assertTrue(ad.read_latest(site, "P-K").get("found"))
            _, ad = adapter(self.root, n, site, "SYNTH-REPLY-%d" % i)
            r = ad.read_latest(site, "P-K")
            self.assertEqual((r.get("found"), r.get("content")), (True, "SYNTH-REPLY-%d" % i), (site, r))
        # project isolation: another project's transaction on the same site is unaffected
        sent(self.mod, self.ad, "s-k7-other", "chatgpt", project="P-OTHER")
        _, ad = adapter(self.root, "s-k7-other", "chatgpt", "SYNTH-OTHER-PROJECT")
        self.assertTrue(ad.read_latest("chatgpt", "P-OTHER").get("found"))
        self.assertFalse(ad.read_latest("chatgpt", "P-K").get("found"))         # P-K has no such transaction
        self.assertTrue(self.mod.file_log.verify_log(self.ad.log_path)["ok"])


class ConsumptionRaceTests2(unittest.TestCase):
    """K08-K11 (added for R09, R10, R11, R12); same setup as ConsumptionRaceTests."""
    setUp = ConsumptionRaceTests.setUp
    tearDown = ConsumptionRaceTests.tearDown

    def test_K08_hash_mismatch_consumes_nothing(self):
        sent(self.mod, self.ad, "s-k")
        rec = {"direction": "extension_to_coordinator",
               "envelope": {"type": "read_result", "found": True, "content": "SYNTH-TAMPERED",
                            "content_sha256": "0" * 64, "reply_to_nonce": "s-k", "streaming": False,
                            "origin": "https://chatgpt.com"}}
        self.ad._wait_outbox = lambda nonce, timeout: rec
        r = self.ad.read_latest("chatgpt", "P-K")
        self.assertEqual((r.get("ok"), r.get("error")), (False, "hash_mismatch"), r)
        self.assertNotIn("content", r)
        self.assertEqual(finals(self.mod, self.ad, "s-k"), [])
        _, ad = adapter(self.root, "s-k", content="SYNTH-VALID")
        self.assertEqual(ad.read_latest("chatgpt", "P-K").get("content"), "SYNTH-VALID")
        self.assertEqual(ad.read_latest("chatgpt", "P-K").get("reason"), "reply_already_consumed")
        self.assertEqual(len(finals(self.mod, self.ad, "s-k")), 1)

    def test_K09_real_send_path_takes_the_transaction_lock(self):
        sent(self.mod, self.ad, "s-k1")
        reader_checked, intent_written, q = CTX.Event(), CTX.Event(), CTX.Queue()
        run_procs([CTX.Process(target=checking_reader_worker, args=(self.root, reader_checked, intent_written, q)),
                   CTX.Process(target=real_send_worker, args=(self.root, reader_checked, intent_written, q))])
        res = dict(drain(q, 2))
        self.assertTrue(res["sender"])
        recs = self.mod.file_log.read_records(self.ad.log_path)
        intent = next(r["seq"] for r in recs if r.get("kind") == "send_intent" and r.get("nonce") == "s-k2")
        for f in finals(self.mod, self.ad, "s-k1"):
            self.assertLess(f["seq"], intent, "Adapter.send wrote its send_intent inside a consumption")

    def test_K10_torn_consumption_record_fails_closed(self):
        sent(self.mod, self.ad, "s-k")
        p = CTX.Process(target=torn_write_worker, args=(self.root,))
        run_procs([p])
        self.assertEqual(p.exitcode, 9)
        _, ad = adapter(self.root, "s-k")                      # restart
        r = ad.read_latest("chatgpt", "P-K")
        self.assertEqual((r.get("ok"), r.get("error")), (False, "ledger_integrity_unknown"), r)
        self.assertNotIn("content", r)
        v = self.mod.file_log.verify_log(self.ad.log_path)
        self.assertFalse(v["ok"])
        self.assertIn("unreadable_record", [x["problem"] for x in v["problems"]])
        with self.assertRaises(ValueError):                    # nothing can be appended (no glued record)
            self.mod.file_log.append_record(self.ad.log_path, {"kind": "message", "project_id": "P-K",
                                                               "message_id": "m-x", "content": "x"})

    def test_K11_orchestrator_resume_after_crash_between_consumption_and_next_send(self):
        import io
        import contextlib
        subprocess.run([sys.executable, os.path.join(PKG, "orchestrator", "run.py"), "--skill-root", self.root,
                        "--mode", "browser_task", "create", "--topic", "t", "--project-id", "P-K11"],
                       capture_output=True, check=True, timeout=60, env=dict(os.environ, PYTHONPATH=""))
        shutil.copyfile(os.path.join(PKG, "orchestrator", "run.py"), os.path.join(self.root, "orchestrator", "run.py"))
        for extra in ("approvals",):
            shutil.copytree(os.path.join(PKG, extra), os.path.join(self.root, extra), dirs_exist_ok=True)
        for n in os.listdir(os.path.join(PKG, "orchestrator")):
            if n.endswith(".py") and not os.path.exists(os.path.join(self.root, "orchestrator", n)):
                shutil.copyfile(os.path.join(PKG, "orchestrator", n), os.path.join(self.root, "orchestrator", n))
        run, r = _runner(self.root)
        # Round 1 is sent through the orchestrator (advance --reply-file).
        reply = os.path.join(self.root, "round-1.txt")
        with open(reply, "w", encoding="utf-8") as handle:
            handle.write("RC15-K11-ROUND-1")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(r.advance("P-K11", reply_file=reply), 0, out.getvalue())
        p = CTX.Process(target=orchestrator_crash_worker, args=(self.root,))
        run_procs([p])
        self.assertEqual(p.exitcode, 9)                        # consumed, then crashed before recording the round
        led = run.file_log.read_records(r.log_path)
        intents_before = [x["nonce"] for x in led if x.get("kind") == "send_intent"]
        for _ in range(2):                                     # resume twice
            run2, r2 = _runner(self.root)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                r2.resume("P-K11")
                code = r2.advance("P-K11")
            res = json.loads(out.getvalue().strip().splitlines()[-1])
            # candidate 7 run.py: stops for manual recovery (not a silent wait), content not replayed
            self.assertEqual((code, res.get("status")), (1, "manual_recovery_required"), res)
            self.assertNotIn("content", res)
        led = run.file_log.read_records(r.log_path)
        self.assertEqual([x["nonce"] for x in led if x.get("kind") == "send_intent"], intents_before)   # no resend
        self.assertFalse([x for x in led if x.get("kind") == "message" and x.get("status") == "received"])
        self.assertEqual(len([x for x in led if x.get("kind") == "adapter_op" and str(x.get("detail", "")).startswith("final:")]), 1)
        self.assertTrue(run.file_log.verify_log(r.log_path)["ok"])


def run_named(source, names):
    """Run named ConsumptionRaceTests against another adapter. {name: passed}."""
    out = {}
    for name in names:
        proc = subprocess.run([sys.executable, os.path.abspath(__file__), "ConsumptionRaceTests." + name],
                              capture_output=True, text=True, timeout=300, env=dict(os.environ, ADAPTER_SOURCE=source))
        out[name] = proc.returncode == 0
    return out


DETECTING = ["test_K01_concurrent_readers_get_one_final_reply",
             "test_K02_consumption_never_follows_a_newer_send_intent"]


@unittest.skipIf(os.environ.get("ADAPTER_SOURCE"), "controls run against the repository adapter only")
class PositiveControlCandidate6(unittest.TestCase):
    """Candidate 6's adapter must FAIL K01 and K02 (the audit finding is detectable)."""

    def test_candidate_6_double_consumes(self):
        if not os.path.isfile(C6_ZIP):
            self.skipTest("candidate 6 ZIP not present (release directory)")
        tmp = tempfile.mkdtemp(prefix="c7-c6-")
        try:
            path = os.path.join(tmp, "adapter.py")
            with zipfile.ZipFile(C6_ZIP) as zf, open(path, "wb") as handle:
                handle.write(zf.read("transport/adapter.py"))
            res = run_named(path, DETECTING)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self.assertEqual({k for k, v in res.items() if v}, set(), res)


@unittest.skipIf(os.environ.get("ADAPTER_SOURCE"), "controls run against the repository adapter only")
class MutationLockRemoved(unittest.TestCase):
    """The transaction lock replaced by a no-op lock: K01 and K02 must FAIL."""

    def test_lock_removed_is_detected(self):
        with open(os.path.join(PKG, "transport", "adapter.py"), encoding="utf-8") as handle:
            src = handle.read()
        old = '        return FileLock(self.log_path + ".tx.lock", timeout=TX_LOCK_TIMEOUT)\n'
        self.assertEqual(src.count(old), 1, "mutation anchor")
        src = src.replace(old, '        import contextlib\n        return contextlib.nullcontext()\n')
        tmp = tempfile.mkdtemp(prefix="c7-mut-")
        try:
            path = os.path.join(tmp, "adapter.py")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(src)
            res = run_named(path, DETECTING)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self.assertEqual({k for k, v in res.items() if v}, set(), res)


@unittest.skipIf(os.environ.get("ADAPTER_SOURCE"), "controls run against the repository adapter only")
class MutationSendPathLockRemoved(unittest.TestCase):
    """Only Adapter.send() stops taking the transaction lock: K09 (the real send path)
    must FAIL, while K02 (whose test sender takes the lock itself) still passes."""

    def test_send_path_lock_removed_is_detected(self):
        with open(os.path.join(PKG, "transport", "adapter.py"), encoding="utf-8") as handle:
            src = handle.read()
        # candidate 8: the send's recovery-gate check sits inside the same lock
        old = "            with self._tx_lock():\n                blockers = self._recovery_blockers(project_id)"
        self.assertEqual(src.count(old), 1, "mutation anchor")
        src = src.replace(old, "            with _Null() if False else __import__('contextlib').nullcontext():\n"
                               "                blockers = self._recovery_blockers(project_id)")
        tmp = tempfile.mkdtemp(prefix="c7-mut2-")
        try:
            path = os.path.join(tmp, "adapter.py")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(src)
            out = {}
            for cls, name in (("ConsumptionRaceTests2", "test_K09_real_send_path_takes_the_transaction_lock"),
                              ("ConsumptionRaceTests", "test_K02_consumption_never_follows_a_newer_send_intent")):
                proc = subprocess.run([sys.executable, os.path.abspath(__file__), cls + "." + name], capture_output=True,
                                      text=True, timeout=300, env=dict(os.environ, ADAPTER_SOURCE=path))
                out[name] = proc.returncode == 0
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self.assertEqual(out, {"test_K09_real_send_path_takes_the_transaction_lock": False,
                               "test_K02_consumption_never_follows_a_newer_send_intent": True}, out)


if __name__ == "__main__":
    unittest.main()
