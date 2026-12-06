#!/usr/bin/env python3
"""Recovery-integrity reproduction (Plus review of 51f6dca).

Usage: python recovery_integrity_repro.py <package root>   (repository or extracted ZIP)

Real Runner, Adapter and ledger of that package; synthetic host; a real crash after
the durable consumption. Prints what the effective transcript and turn progression
look like after each manual recovery. Synthetic data only.
"""
import contextlib
import io
import json
import multiprocessing as mp
import os
import shutil
import sys

SRC = os.path.abspath(sys.argv[1])
os.environ["RUN_SOURCE"] = SRC
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tests"))
import test_advance_native as adv  # noqa: E402

PID = adv.PID
T1, T2 = "RC15-V-ROUND-1", "RC15-V-ROUND-2"
SCRIPT = {adv._sha(T1): [("SYNTH-V-REPLY-1", False)], adv._sha(T2): [("SYNTH-V-REPLY-2", False)]}


def setup():
    root, tmp = adv.make_root(SRC), adv.tempfile.mkdtemp()
    run, r = adv.runner(root, SCRIPT)
    adv.call(r.create, "t", PID)
    path = os.path.join(tmp, "t1.txt")
    open(path, "w", encoding="utf-8").write(T1)
    adv.call(r.advance, PID, reply_file=path, site="chatgpt")
    p = mp.get_context("spawn").Process(target=adv.crash_after_consume_worker, args=(root, SCRIPT))
    p.start()
    p.join(60)
    assert p.exitcode == 9
    run, r = adv.runner(root, SCRIPT)
    final = [x for x in run.file_log.read_records(r.log_path) if str(x.get("detail", "")).startswith("final:")][0]
    return root, tmp, run, r, final


def append(run, r, tmp, rec):
    path = os.path.join(tmp, rec["message_id"] + ".json")
    json.dump(rec, open(path, "w", encoding="utf-8"))
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return run.file_log.main(["append", "--log", r.log_path, "--record-file", path])


def recovery(final, mid, turn, **over):
    rec = {"kind": "message", "project_id": PID, "message_id": mid, "read_nonce": final["nonce"],
           "reply_to_nonce": final["detail"][len("final:"):], "sender": "chatgpt", "origin": final["origin"],
           "turn_number": turn, "content": final["content"], "status": "received"}
    rec.update(over)
    return rec


def next_turn(r):
    """What the operator reads from `status --project-id`: current turn + 1."""
    return r._turn_number(PID) + 1


def continue_round(run, r, tmp):
    path = os.path.join(tmp, "t2.txt")
    open(path, "w", encoding="utf-8").write(T2)
    resume = adv.call(r.resume, PID)
    send = adv.call(r.advance, PID, reply_file=path, site="chatgpt")
    read = adv.call(r.advance, PID, site="chatgpt")
    msgs = [(m.get("turn_number"), m.get("status"), m.get("content")) for m in run.file_log.read_records(r.log_path)
            if m.get("kind") == "message" and m.get("project_id") == PID]
    out = {"resume": (resume[0], resume[1].get("status")), "send_turn": send[1].get("turn_number"),
           "read_turn": read[1].get("turn_number"), "ledger_messages": msgs}
    if hasattr(run.file_log, "project_view"):
        view = run.file_log.project_view(run.file_log.read_records(r.log_path), PID)
        out["effective"] = [(m.get("turn_number"), m.get("status"), m.get("content")) for m in view["effective"]]
        out["rejected"] = [(x["message_id"], x["reason"]) for x in view["rejected"]]
    else:
        out["effective"] = "(51f6dca has no separate view: every ledger message counts)"
    return out


def case(title, fn):
    root, tmp, run, r, final = setup()
    try:
        print("== " + title)
        for k, v in fn(run, r, tmp, final).items():
            print("   %-16s %s" % (k, v))
    finally:
        shutil.rmtree(root, ignore_errors=True)
        shutil.rmtree(tmp, ignore_errors=True)


def c1(run, r, tmp, final):
    append(run, r, tmp, recovery(final, "m-rec-turn99", 99))     # correct except turn_number
    first = adv.call(r.resume, PID)
    append(run, r, tmp, recovery(final, "m-rec-turn-ok", next_turn(r)))   # then the correct turn
    out = {"resume_after_99": (first[0], first[1].get("status"))}
    out.update(continue_round(run, r, tmp))
    return out


def c2(run, r, tmp, final):
    append(run, r, tmp, recovery(final, "m-rec-bad", next_turn(r), content="SYNTH-WRONG"))   # wrong content
    append(run, r, tmp, recovery(final, "m-rec-good", next_turn(r)))                         # then correct
    return continue_round(run, r, tmp)


def c4(run, r, tmp, final):
    # the consumed record's content altered on disk; its stored hash left as it was
    lines = open(r.log_path, encoding="utf-8").read().splitlines()
    i = next(k for k, l in enumerate(lines) if final["nonce"] in l and '"adapter_op"' in l)
    rec = json.loads(lines[i])
    rec["content"] = "SYNTH-ALTERED-CONSUMED"
    lines[i] = json.dumps(rec)
    open(r.log_path, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    altered = dict(final, content="SYNTH-ALTERED-CONSUMED")
    append(run, r, tmp, recovery(altered, "m-rec-altered", 2))
    out = continue_round(run, r, tmp)
    out["verify_log_ok"] = run.file_log.verify_log(r.log_path)["ok"]
    return out


def c4b(run, r, tmp, final):
    # a recovery line written to the ledger with a stored hash that does not match its content
    rec = recovery(final, "m-rec-badhash", 2)
    rec.update(content_sha256="0" * 64, content_len=len(final["content"]), seq=99, ts="x")
    with open(r.log_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(rec) + "\n")
    out = continue_round(run, r, tmp)
    out["verify_log_ok"] = run.file_log.verify_log(r.log_path)["ok"]
    return out


if __name__ == "__main__":
    print("package:", SRC)
    case("1. correct recovery record with turn_number 99, then the correct turn", c1)
    case("2. incorrect recovery (wrong content), then correct recovery", c2)
    case("4a. consumed record altered on disk, recovery matches the altered content", c4)
    case("4b. recovery line whose stored content hash does not match its content", c4b)
