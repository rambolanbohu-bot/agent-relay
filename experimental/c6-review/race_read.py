#!/usr/bin/env python3
"""Candidate 6 audit finding: concurrent read_latest consumes one final reply twice.

N real processes call Adapter.read_latest() for the same project/site at the same
moment (released by a start-time barrier). Each sees the same final reply (the
native host round trip is stubbed: _wait_outbox returns that reply). Safe
behaviour: exactly ONE returns found:true; the ledger holds one "final:" record.

    python race_read.py [ADAPTER_SOURCE] [rounds] [procs]
Synthetic data only."""
import importlib.util, json, multiprocessing as mp, os, shutil, sys, tempfile, time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def load(src):
    spec = importlib.util.spec_from_file_location("adapter_race", src)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def worker(src, root, start, q):
    mod = load(src)
    ad = mod.Adapter(root)
    ad.native_host_connected = lambda: True
    ad._write_command = lambda cmd: None
    rec = {"direction": "extension_to_coordinator",
           "envelope": {"type": "read_result", "found": True, "content": "SYNTH-FINAL-REPLY",
                        "reply_to_nonce": "s-race", "streaming": False, "origin": "https://chatgpt.com"}}
    ad._wait_outbox = lambda nonce, timeout: rec
    while time.time() < start:
        pass
    r = ad.read_latest("chatgpt", "P-R")
    q.put(bool(r.get("ok") and r.get("found")))


def round_(src, procs):
    root = tempfile.mkdtemp(prefix="c6-race-")
    try:
        for d in ("transport", "orchestrator"):
            os.makedirs(os.path.join(root, d))
        shutil.copyfile(src, os.path.join(root, "transport", "adapter.py"))
        for n in ("file_log.py", "locking.py"):
            shutil.copyfile(os.path.join(REPO, "orchestrator", n), os.path.join(root, "orchestrator", n))
        src_copy = os.path.join(root, "transport", "adapter.py")
        mod = load(src_copy)
        ad = mod.Adapter(root)
        mod.file_log.send_intent(ad.log_path, "P-R", "m-s-race", "s-race", "0" * 64, 10, extra={"site": "chatgpt"})
        mod.file_log.send_confirm(ad.log_path, "m-s-race", "sent")
        q = mp.Queue()
        start = time.time() + 1.0
        ps = [mp.Process(target=worker, args=(src_copy, root, start, q)) for _ in range(procs)]
        for p in ps:
            p.start()
        for p in ps:
            p.join(60)
        found = sum(q.get() for _ in ps)
        finals = sum(1 for r in mod.file_log.read_records(ad.log_path)
                     if r.get("kind") == "adapter_op" and r.get("status") == "ok"
                     and r.get("detail") == "final:s-race")
        return found, finals
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else os.path.join(REPO, "transport", "adapter.py")
    rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 20
    procs = int(sys.argv[3]) if len(sys.argv) > 3 else 4
    bad = 0
    for i in range(rounds):
        found, finals = round_(src, procs)
        if found != 1 or finals != 1:
            bad += 1
        print(json.dumps({"round": i, "found_true": found, "final_records": finals}))
    print(json.dumps({"rounds": rounds, "procs": procs, "double_consumed_rounds": bad}))
    sys.exit(1 if bad else 0)
