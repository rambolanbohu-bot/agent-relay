import os, re, shutil, sys, tempfile
sys.path.insert(0, "tests")
import test_recovery_gate as g
def last_assert(out):
    m = [l for l in out.splitlines() if re.match(r"^(AssertionError|[A-Za-z]+Error)", l)]
    return (m[-1] if m else out.strip().splitlines()[-1])[:200]
tmp = tempfile.mkdtemp(); g._extract(g.C7_ZIP, tmp)
print("== Candidate 7 positive control")
for n, (ok, out) in g.run_named(tmp, list(g.C7_DETECTING)).items():
    print("%-75s %s marker=%s | %s" % (n.split(".")[1], "PASSED" if ok else "FAILED", g.C7_DETECTING[n] in out, last_assert(out)))
for n in ("RecoveryGateTests.test_G09_unrelated_project_keeps_working", "RecoveryGateTests.test_G12_correct_recovery_continues_exactly_once",
          "RecoveryGateTests.test_G14_corruption_or_failed_write_never_clears", "NormalRoundsTests.test_G13_normal_three_rounds_no_spurious_pause",
          "LockOrderTests.test_L01_lock_order_and_no_nested_acquisition",
          "AdapterEntryTests.test_E02_standalone_adapter_use_is_not_gated"):
    (ok, out), = g.run_named(tmp, [n]).values()
    print("%-75s %s (not in the detecting set) | %s" % (n.split(".")[1], "PASSED" if ok else "FAILED", "" if ok else last_assert(out)))
print("== Mutations")
for label, spec in g.MUTATIONS.items():
    edits, test, marker = spec[:-2], spec[-2], spec[-1]
    t = tempfile.mkdtemp()
    for d in ("orchestrator", "transport", "approvals"):
        shutil.copytree(d, os.path.join(t, d), ignore=shutil.ignore_patterns("__pycache__", "state", "*.exe", "extension", "native_host"))
    for rel, old, new in edits:
        pth = os.path.join(t, rel); src = open(pth, encoding="utf-8").read().replace("\r\n", "\n")
        assert src.count(old) == 1, (label, rel); open(pth, "w", encoding="utf-8").write(src.replace(old, new))
    (ok, out), = g.run_named(t, [test]).values()
    print("%-50s %-62s %s marker=%s | %s" % (label, test.split(".")[1], "PASSED" if ok else "FAILED", marker in out, last_assert(out)))
