"""w_harness logic, tested on any OS. These tests are SIMULATED and prove nothing about Windows."""
import io
import json
import os
import sys
import subprocess
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import w_harness as w  # noqa: E402


def fresh_batch(root):
    """Every candidate-2 write belongs to an acceptance batch; tests start one like W0 does."""
    w.set_context(w.CURRENT_CANDIDATE, None)
    return w.new_batch(root)


def report(env="windows_real_chrome", ext="pass", host="native_host_connected", listed=True, attempts=0,
           chatgpt=None, muse=None):
    def page(count=1, fb=()):
        return [{"dom": {"status": "pass", "dom": {"composer_count": count},
                         "selector_fallback_groups": list(fb)}}]
    return {"environment": env, "checks": {
        "extension": {"status": ext},
        "service_worker": {"status": "pass", "worker_listed": listed, "host_signal": host,
                           "reconnect_attempts": attempts},
        "chatgpt": chatgpt if chatgpt is not None else page(),
        "muse": muse if muse is not None else page()}}


@unittest.skipIf(sys.platform == "win32", "asserts the non-Windows refusal")
class NonWindowsRefusalTests(unittest.TestCase):
    def test_windows_result_cannot_be_written_off_windows(self):
        with tempfile.TemporaryDirectory() as root:
            fresh_batch(root)
            code = w.main(["--root", root, "record", "--task", "W2", "--status", "PASS"])
            self.assertEqual(code, 4)
            self.assertFalse(os.path.exists(os.path.join(w.evidence_base(root), "W2")))

    def test_simulated_results_never_count_as_acceptance(self):
        with tempfile.TemporaryDirectory() as root:
            fresh_batch(root)
            for task in ("W0",) + w.TASKS:
                w.write_result(root, task, "PASS", simulate=True)
            results = w.load_results(root)
            self.assertEqual({r["environment"] for r in results.values()}, {"simulated"})
            overall, rows = w.verdict(results)
            self.assertEqual(overall, "NOT_ACCEPTED")
            self.assertEqual({s for _, s in rows}, {"NOT_WINDOWS"})


class VerdictTests(unittest.TestCase):
    def results(self, **over):
        base = {t: {"environment": "windows_real_chrome", "status": "PASS"} for t in ("W0",) + w.TASKS}
        base.update(over)
        return base

    def test_all_pass_on_windows_is_accepted(self):
        self.assertEqual(w.verdict(self.results())[0], "ACCEPTED")

    def test_any_missing_failed_or_not_run_blocks_acceptance(self):
        for bad in (None, {"environment": "windows_real_chrome", "status": "FAIL"},
                    {"environment": "windows_real_chrome", "status": "NOT_RUN"},
                    {"environment": "windows_real_chrome", "status": "BLOCKED"}):
            self.assertEqual(w.verdict(self.results(W7=bad))[0], "NOT_ACCEPTED")

    def test_unknown_task_and_status_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            fresh_batch(root)
            with self.assertRaises(w.HarnessError):
                w.task_dir(root, "W99")
            with self.assertRaises(w.HarnessError):
                w.write_result(root, "W1", "MAYBE", simulate=True)

    def test_leaky_evidence_is_refused(self):
        with tempfile.TemporaryDirectory() as root:
            fresh_batch(root)
            with self.assertRaises(w.HarnessError):
                w.write_result(root, "W1", "PASS", {"url": "https://chatgpt.com/c/1"}, simulate=True)


class EvaluationTests(unittest.TestCase):
    def test_w3(self):
        self.assertEqual(w.evaluate_diagnosis("W3", report())[0], "PASS")
        self.assertEqual(w.evaluate_diagnosis("W3", report(ext="extension_missing"))[0], "FAIL")
        self.assertEqual(w.evaluate_diagnosis("W3", report(listed=False))[0], "FAIL")

    def test_evidence_must_be_labelled_windows(self):
        for label in ("simulated", "cloud_linux_headless"):
            status, checks = w.evaluate_diagnosis("W3", report(env=label))
            self.assertEqual(status, "FAIL")
            self.assertEqual(checks["reason"], "evidence_not_labelled_windows")

    def test_w4_host_signal_expectation(self):
        ok = report(host="native_host_not_registered")
        self.assertEqual(w.evaluate_diagnosis("W4", ok, "native_host_not_registered")[0], "PASS")
        self.assertEqual(w.evaluate_diagnosis("W4", ok, "native_host_connected")[0], "FAIL")
        self.assertEqual(w.evaluate_diagnosis("W4", ok, None)[0], "FAIL")
        storm = report(host="native_host_connected", attempts=4)
        self.assertEqual(w.evaluate_diagnosis("W4", storm, "native_host_connected")[0], "FAIL")

    def test_w5_needs_a_composer_on_both_sites(self):
        self.assertEqual(w.evaluate_diagnosis("W5", report())[0], "PASS")
        zero = [{"dom": {"status": "pass", "dom": {"composer_count": 0}, "selector_fallback_groups": []}}]
        self.assertEqual(w.evaluate_diagnosis("W5", report(muse=zero))[0], "FAIL")
        self.assertEqual(w.evaluate_diagnosis("W5", report(chatgpt=[]))[0], "FAIL")

    def test_w12_needs_a_full_length_clean_soak(self):
        good = {"status": "completed", "rounds": 120, "ok_rounds": 120, "mcp_unavailable_rounds": 0,
                "relay_affected": False}
        self.assertEqual(w.evaluate_soak(good, 120)[0], "PASS")
        smoke = dict(good, rounds=3, ok_rounds=3)
        self.assertEqual(w.evaluate_soak(smoke, 3)[0], "FAIL")  # a smoke run never passes
        self.assertEqual(w.evaluate_soak(dict(good, ok_rounds=119), 120)[0], "FAIL")
        self.assertEqual(w.evaluate_soak(dict(good, mcp_unavailable_rounds=1), 120)[0], "FAIL")
        self.assertEqual(w.evaluate_soak({"status": "degraded_stop", "rounds": 3}, 120)[0], "FAIL")

    def test_task_list_matches_the_task_book(self):
        book = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "TASKBOOK.md"),
                    encoding="utf-8").read()
        for task in w.TASKS:
            self.assertIn("### %s " % task, book, task)
        self.assertEqual(len(w.TASKS), 16)
        self.assertEqual(w.tasks_for("3"), w.TASKS[:14])  # W15 exists from candidate 4 on
        self.assertEqual(w.tasks_for("4"), w.TASKS[:15])  # W16 (real-customer UAT) from candidate 5 on
        self.assertEqual(w.tasks_for("5"), w.TASKS)
        self.assertEqual(w.tasks_for("6"), w.TASKS)
        self.assertEqual(w.tasks_for("7"), w.TASKS)
        self.assertEqual(w.tasks_for("8"), w.TASKS)

    def test_parse_counts(self):
        text = "x\nTests run: 327, failures: 0, errors: 0, skipped: 7\nSUITE: PASS"
        self.assertEqual(w.parse_unittest_counts(text), {"run": 327, "failures": 0, "errors": 0, "skipped": 7})
        self.assertIsNone(w.parse_unittest_counts("nothing"))


class HandoffTests(unittest.TestCase):
    INFO = {"FREEZE_COMMIT": "1d84bba2c0e34b10881313630ee4bcf9fecf4386", "SOURCE_COMMIT": "a" * 40,
            "ZIP_NAME": "rc15-candidate-aaaaaaa.zip", "ZIP_SHA256": "b" * 64}

    def test_handoff_is_complete_and_has_no_placeholders(self):
        import make_handoff
        text = make_handoff.render(self.INFO)
        for key in make_handoff.KEYS:
            self.assertNotIn("{%s}" % key, text)
        for value in self.INFO.values():
            self.assertIn(value, text)
        for task in w.tasks_for("1"):
            self.assertIn("### %s " % task, text)
        for needle in ("com.agentrelay.host.rc15", "不覆盖用户已有的 RC14", "HOLD", "测试账号",
                       "2 小时", "NOT_ACCEPTED", "git merge-base --is-ancestor"):
            self.assertIn(needle, text, needle)

    def test_every_task_appears_in_the_execution_order(self):
        import make_handoff
        text = make_handoff.render(self.INFO)
        order = text.split("## 3. 执行顺序")[1].split("## 4.")[0]
        for task in w.tasks_for("1"):
            self.assertIn(task + " ", order, task)

    def test_committed_handoff_matches_its_inputs(self):
        import make_handoff
        if not os.path.exists(make_handoff.BUILD_INFO):
            self.skipTest("candidate not built yet")
        self.assertEqual(make_handoff.main(["--check"]), 0)


class CandidateIntegrityTests(unittest.TestCase):
    """The committed candidate artifacts must describe each other exactly."""

    def setUp(self):
        import make_handoff
        self.dir = os.path.dirname(make_handoff.BUILD_INFO)
        if not os.path.exists(make_handoff.BUILD_INFO):
            self.skipTest("candidate not built yet")
        with open(make_handoff.BUILD_INFO, encoding="utf-8") as handle:
            self.info = json.load(handle)

    def test_zip_hash_sidecar_and_info_agree(self):
        import hashlib
        path = os.path.join(self.dir, self.info["zip_name"])
        with open(path, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
        self.assertEqual(digest, self.info["zip_sha256"])
        with open(path + ".sha256", encoding="utf-8") as handle:
            self.assertEqual(handle.read().split()[0], digest)

    def test_zip_passes_the_package_check_and_has_no_dev_content(self):
        import zipfile
        sys.path.insert(0, os.path.join(os.path.dirname(w.REPO), os.path.basename(w.REPO), "tests"))
        import check_package
        path = os.path.join(self.dir, self.info["zip_name"])
        # Candidate 1 is judged by the rules it was built under (no candidate-2 files).
        self.assertEqual(check_package.check_zip(path, required=check_package.REQUIRED_FILES_CANDIDATE_1), [])
        names = zipfile.ZipFile(path).namelist()
        self.assertFalse([n for n in names if n.split("/")[0] in ("experimental", "candidate", ".git", ".github")])

    def test_file_list_matches_the_zip_manifest(self):
        import zipfile
        path = os.path.join(self.dir, self.info["zip_name"])
        manifest = json.loads(zipfile.ZipFile(path).read("MANIFEST.json"))
        with open(os.path.join(self.dir, "FILE-LIST.txt"), encoding="utf-8") as handle:
            rows = [line.rstrip("\n").split("\t") for line in handle if not line.startswith("#")]
        self.assertEqual({r[0]: r[1] for r in rows}, manifest["files"])
        self.assertEqual(len(rows), self.info["manifest_file_count"])

    def test_status_is_hold_and_executors_default_disabled(self):
        self.assertIn("HOLD", self.info["status"])
        self.assertIn("NOT A RELEASE", self.info["status"])
        self.assertEqual(self.info["executors_default"], "disabled")
        self.assertEqual(self.info["core_tests_inside_built_directory"]["failures"], 0)


def _pair(streaming, diag_state, ready=True, composer=1, stability=None, completed=None):
    return {"diag": {"composer_count": composer, "reply_state": diag_state, "stability": stability},
            "truth": {"ready": ready, "streaming": streaming, "completed": completed}}


class QuantifiedW6Tests(unittest.TestCase):
    def good(self):
        pairs = [_pair(True, "streaming") for _ in range(15)] + [_pair(False, "idle") for _ in range(15)]
        pairs += [_pair(False, "idle", stability="stable", completed=True) for _ in range(5)]
        return pairs

    def test_accurate_diagnostics_pass(self):
        result = w.score_w6(self.good())
        self.assertEqual(result["status"], "PASS", result["reasons"])
        self.assertEqual(result["authority"], "none")

    def test_too_few_or_one_sided_samples_fail(self):
        self.assertIn("too_few_samples", w.score_w6(self.good()[:10])["reasons"])
        one_sided = [_pair(False, "idle") for _ in range(40)]
        self.assertIn("too_few_per_generation_state", w.score_w6(one_sided)["reasons"])

    def test_misclassified_generation_state_fails(self):
        pairs = self.good()
        for p in pairs[:6]:
            p["diag"]["reply_state"] = "idle"  # said idle while the page was streaming
        result = w.score_w6(pairs)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any(r.startswith("generation_state_below") for r in result["reasons"]))

    def test_composer_misses_fail(self):
        pairs = self.good()
        for p in pairs[:5]:
            p["diag"]["composer_count"] = 0
        self.assertTrue(any(r.startswith("composer_detection_below") for r in w.score_w6(pairs)["reasons"]))

    def test_one_false_stable_fails_even_if_rates_are_fine(self):
        pairs = self.good() + [_pair(True, "streaming", stability="stable", completed=False)]
        pairs += [_pair(False, "idle", stability="stable", completed=True) for _ in range(40)]
        result = w.score_w6(pairs)
        self.assertEqual(result["metrics"]["false_stable"], 1)
        self.assertEqual(result["status"], "FAIL")


class RelayRunW14Tests(unittest.TestCase):
    def rounds(self, n=24, **over):
        base = {"sent": True, "reply": True, "uncertain": False, "duplicate": False, "resent": False,
                "stopped_safely": True}
        base.update(over)
        return [dict(base, round=i) for i in range(n)]

    def test_clean_two_hour_run_passes(self):
        self.assertEqual(w.evaluate_relay_run(self.rounds(), 7300)["status"], "PASS")

    def test_diagnostics_stability_cannot_stand_in_for_relay_results(self):
        self.assertIn("too_few_rounds", w.evaluate_relay_run(self.rounds(3), 7300)["reasons"])
        self.assertIn("shorter_than_two_hours", w.evaluate_relay_run(self.rounds(), 3600)["reasons"])

    def test_duplicates_and_resends_are_never_acceptable(self):
        for field in ("duplicate", "resent"):
            rounds = self.rounds()
            rounds[3][field] = True
            result = w.evaluate_relay_run(rounds, 7300)
            self.assertEqual(result["status"], "FAIL", field)

    def test_failures_must_stop_safely_and_stay_under_five_percent(self):
        rounds = self.rounds()
        rounds[5].update(reply=False, uncertain=True, stopped_safely=True)
        self.assertEqual(w.evaluate_relay_run(rounds, 7300)["status"], "PASS")  # 23/24 = 95.8%
        rounds[6].update(reply=False)
        self.assertEqual(w.evaluate_relay_run(rounds, 7300)["status"], "FAIL")  # 22/24
        rounds = self.rounds()
        rounds[5].update(reply=False, stopped_safely=False)
        self.assertIn("failures_not_stopped_safely_must_be_zero", w.evaluate_relay_run(rounds, 7300)["reasons"])


class InstalledIdentityTests(unittest.TestCase):
    def build(self, tmp):
        import zipfile
        import hashlib
        zp = os.path.join(tmp, "c.zip")
        files = {"SKILL.md": b"skill", "orchestrator/run.py": b"run", "transport/x.js": b"x"}
        manifest = {"files": {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}}
        mbytes = json.dumps(manifest).encode()
        with zipfile.ZipFile(zp, "w") as zf:
            for k, v in files.items():
                zf.writestr(k, v)
            zf.writestr("MANIFEST.json", mbytes)
        inst = os.path.join(tmp, "inst")
        for k, v in files.items():
            os.makedirs(os.path.dirname(os.path.join(inst, k)), exist_ok=True)
            open(os.path.join(inst, k), "wb").write(v)
        open(os.path.join(inst, "MANIFEST.json"), "wb").write(mbytes)
        json.dump({"host_name": "com.agentrelay.host.rc15", "dest_dir": inst},
                  open(os.path.join(inst, "install-manifest.json"), "w"))
        return zp, inst

    def test_matching_install_passes_and_state_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            zp, inst = self.build(tmp)
            os.makedirs(os.path.join(inst, "orchestrator", "state"))
            open(os.path.join(inst, "orchestrator", "state", "discussion.jsonl"), "w").write("{}")
            self.assertEqual(w.check_installed_identity(inst, zp)["ok"], True)

    def test_edited_missing_rc14_or_source_checkout_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            zp, inst = self.build(tmp)
            open(os.path.join(inst, "SKILL.md"), "wb").write(b"edited")
            self.assertIn("modified:SKILL.md", w.check_installed_identity(inst, zp)["problems"])
            os.remove(os.path.join(inst, "transport", "x.js"))
            self.assertIn("missing:transport/x.js", w.check_installed_identity(inst, zp)["problems"])
        with tempfile.TemporaryDirectory() as tmp:
            zp, inst = self.build(tmp)
            json.dump({"host_name": "com.agentrelay.host", "dest_dir": inst},
                      open(os.path.join(inst, "install-manifest.json"), "w"))
            self.assertTrue([p for p in w.check_installed_identity(inst, zp)["problems"]
                             if p.startswith("host_name_is_")])
            os.makedirs(os.path.join(inst, "experimental"))
            self.assertIn("must_not_exist:experimental", w.check_installed_identity(inst, zp)["problems"])
        with tempfile.TemporaryDirectory() as tmp:
            zp, inst = self.build(tmp)
            self.assertFalse(w.check_installed_identity(tmp, zp)["ok"])  # a directory that is not the install


class W6CollectionTests(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, os.path.join(w.REPO, "experimental", "rc15-devtools"))
        import fake_mcp
        from devtools_session import DevToolsSession
        self.fake_mcp = fake_mcp
        self.client = fake_mcp.FakeClient()
        self.session = DevToolsSession("n", "e", client_factory=lambda: self.client, sleep=lambda s: None)
        self.session.start()

    def test_pair_uses_content_script_as_truth_and_mcp_as_observation(self):
        sample = w.collect_w6_sample(self.session, self.fake_mcp.EXT_ID, "chatgpt",
                                     {"composer_found": True, "streaming": False}, "2026-12-03T00:00:00+00:00",
                                     sleep=lambda s: None)
        self.assertEqual(sample["diag"]["reply_state"], "idle")
        self.assertEqual(sample["diag"]["stability"], "stable")
        self.assertEqual(sample["truth"], {"ready": True, "streaming": False, "completed": None})

    def test_missing_page_is_a_missed_observation_not_a_guess(self):
        self.assertIsNone(w.collect_w6_sample(self.session, self.fake_mcp.EXT_ID, "muse",
                                              {"composer_found": True, "streaming": False}, "t"))

    def test_health_truth_extraction_handles_nesting(self):
        reply = {"ok": True, "detail": {"type": "health_result", "composer_found": True, "streaming": True}}
        self.assertEqual(w.find_health_truth(reply), {"composer_found": True, "streaming": True})
        self.assertEqual(w.find_health_truth({"streaming": "yes"}), {})

    def test_completion_truth_comes_from_receipts_only(self):
        def line(second, kind, site="chatgpt.com", **extra):
            return json.dumps({
                "ts": "2026-12-03T00:00:%02d+00:00" % second,
                "direction": "extension_to_coordinator",
                "envelope": dict(type=kind, origin="https://" + site, **extra),
            })

        events = w.parse_outbox_events([
            line(10, "send_result", ok=True), "not json",
            line(20, "reply_complete", site="muse.ai"),
            line(30, "reply_complete"),
            line(45, "send_result", ok=False),
            line(50, "send_result", ok=True),
        ])
        samples = [{"t": "2026-12-03T00:00:%02d+00:00" % second,
                    "site": "chatgpt", "truth": {}} for second in (5, 20, 40, 55)]
        out = w.annotate_completed(samples, events)
        self.assertEqual([s["truth"]["completed"] for s in out], [None, False, True, False])


class EvidenceRegressionTests(unittest.TestCase):
    def test_full_w0_command_then_w7_scan(self):
        with tempfile.TemporaryDirectory() as root:
            cmd = [sys.executable, w.__file__, "--root", root]
            windows = sys.platform == "win32"
            if not windows:
                cmd.append("--simulate")
            done = subprocess.run(cmd + ["env"], cwd=w.REPO, capture_output=True,
                                  text=True, encoding="utf-8", timeout=180)
            report = json.loads(done.stdout)
            path = Path(report["file"])
            evidence = json.loads(path.read_text(encoding="utf-8"))
            head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=w.REPO, text=True).strip()
            self.assertEqual(evidence["checks"]["git_sha"], head)
            self.assertEqual((evidence["candidate"], evidence["zip_sha256"], evidence["batch"]),
                             ("8", w.CANDIDATES["8"]["sha256"], report["batch"]))
            self.assertTrue(report["batch"].startswith("c8-"))
            self.assertIs(evidence["checks"]["candidate8_zip_sha256_ok"], True)
            self.assertIs(evidence["checks"]["candidate7_zip_unchanged"], True)
            self.assertIs(evidence["checks"]["candidate6_zip_unchanged"], True)
            self.assertIs(evidence["checks"]["candidate5_zip_unchanged"], True)
            self.assertIs(evidence["checks"]["candidate4_zip_unchanged"], True)
            self.assertIs(evidence["checks"]["candidate3_zip_unchanged"], True)
            self.assertIs(evidence["checks"]["candidate2_zip_unchanged"], True)
            self.assertIs(evidence["checks"]["candidate1_zip_unchanged"], True)
            self.assertEqual(evidence["environment"], "windows_real_chrome" if windows else "simulated")
            self.assertEqual(done.returncode, 0 if report["W0"] == "PASS" else 1)
            if not windows:
                self.assertEqual(report["W0"], "FAIL")
            scan = subprocess.run(cmd + ["leakscan", "--date", path.parents[1].name],
                                  capture_output=True, text=True, timeout=90)
            self.assertEqual((scan.returncode, json.loads(scan.stdout)), (0, {"leaks": []}))

    def test_fixed_baseline_resolves_to_local_commit(self):
        if w.local_commit(w.ACCEPTANCE_BASELINE) is None:
            self.skipTest("acceptance baseline unavailable in a shallow checkout")
        with tempfile.TemporaryDirectory() as root:
            fresh_batch(root)
            w.write_result(root, "W0", "FAIL", {"git_sha": w.ACCEPTANCE_BASELINE}, simulate=True)
            self.assertEqual(w.main(["--root", root, "leakscan"]), 0)

    def test_write_and_rescan_reject_same_sensitive_values(self):
        published = {c["build_commit"] for c in w.CANDIDATES.values()}
        local = next(sha for sha in (w.local_commit(r) for r in ("HEAD", "HEAD~1", "HEAD~2"))
                     if sha and sha not in published)  # HEAD may itself be a (masked) build commit
        cases = (
            ({"git_sha": "a" * 40}, "", "W0"),
            ({"candidate_zip_sha256": "a" * 64}, "", "W0"),
            ({"outer": {"git_sha": local}}, "", "W0"),
            ({"git_sha": local}, "", "W1"),
            ({}, "fingerprint " + "b" * 64, "W0"),
            ({}, "ghp_" + "q" * 36, "W1"),
            ({}, "Bearer fictitious-1234", "W1"),
            ({"outer": [{"cookie": "fake"}]}, "", "W1"),
            ({"outer": {"api_key": "fake"}}, "", "W1"),
            ({"outer": {"authorization": "fake"}}, "", "W1"),
            ({"outer": {"ghp_" + "z" * 36: True}}, "", "W1"),
            ({}, "x" * 500 + " Cookie: fake", "W1"),
        )
        for checks, notes, task in cases:
            with self.subTest(task=task), tempfile.TemporaryDirectory() as root:
                fresh_batch(root)
                with self.assertRaisesRegex(w.HarnessError, "evidence_leak"):
                    w.write_result(root, task, "FAIL", checks, notes, simulate=True)
                path = Path(w.task_dir(root, task)) / "result.json"
                self.assertFalse(path.exists())
                path.write_text(json.dumps(dict(task=task, checks=checks, notes=notes)), encoding="utf-8")
                self.assertEqual(w.main(["--root", root, "leakscan"]), 1)

    def test_windows_label_is_refused_off_windows(self):
        with tempfile.TemporaryDirectory() as root, patch.object(w.sys, "platform", "linux"):
            fresh_batch(root)
            self.assertEqual(w.main(["--root", root, "record", "--task", "W2", "--status", "PASS"]), 4)
            self.assertFalse((Path(w.evidence_base(root)) / "W2").exists())

    def test_known_failure_reasons_and_w1_dist_key_are_scannable(self):
        cases = [
            ("W1", {"dist_verify_exit": 1}),
            ("W6", {"reasons": ["too_few_per_generation_state", "false_stable_before_completion"]}),
        ]
        with tempfile.TemporaryDirectory() as root:
            fresh_batch(root)
            for task, checks in cases:
                w.write_result(root, task, "FAIL", checks, simulate=True)
            self.assertEqual(w.main(["--root", root, "leakscan"]), 0)


class PersistentSessionTests(unittest.TestCase):
    """W3 lifecycle fix: one MCP session (= one MCP-launched Chrome) serves every
    observation; W3 criteria are unchanged and simulated runs never PASS."""

    def setUp(self):
        sys.path.insert(0, os.path.join(w.REPO, "experimental", "rc15-devtools"))
        import fake_mcp
        self.fake = fake_mcp
        self.made, self.sessions = [], []

    def factory(self, pages_bodies):
        from devtools_session import DevToolsSession
        state = {"n": 0}

        def list_pages(arguments):
            body = pages_bodies[min(state["n"], len(pages_bodies) - 1)]
            state["n"] += 1
            return self.fake.text(body, error=body.startswith("The browser is already running"))

        def make(node, entry, **kwargs):
            self.made.append(kwargs)
            client = self.fake.FakeClient(responses={"list_pages": list_pages})
            session = DevToolsSession(node, entry, client_factory=lambda: client, sleep=lambda s: None)
            closes = []
            original = session.close
            session.close = lambda: (closes.append(1), original())
            session.closes = closes
            self.sessions.append(session)
            return session
        return make

    def args(self, root, pages_bodies, **over):
        import argparse
        fresh_batch(root)
        base = dict(root=root, simulate=True, node="node", entry="entry", profile="/p", headed=True,
                    extension_id=self.fake.EXT_ID, extension_dir=None, skill_root=None,
                    settle_seconds=5.0, max_minutes=5.0, control_file=None,
                    session_factory=self.factory(pages_bodies))
        now = [0.0]
        base["clock"] = lambda: now[0]
        base["sleep"] = lambda seconds: now.__setitem__(0, now[0] + seconds)
        base.update(over)
        return argparse.Namespace(**base)

    def run_session(self, args, commands):
        import io
        from contextlib import redirect_stdout
        out = io.StringIO()
        with patch.object(w.sys, "stdin", io.StringIO(commands)), redirect_stdout(out):
            code = w.cmd_session(args)
        return code, [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]

    SW = "## Extension Service Workers\nsw-1: chrome-extension://jeelmedmciafjnfdpnjgbgipplcddhka/background.js"
    BLANK = "## Pages\n1: about:blank [selected]"

    def test_one_browser_for_all_commands_and_closed_once(self):
        with tempfile.TemporaryDirectory() as root:
            code, lines = self.run_session(self.args(root, [self.BLANK + "\n" + self.SW]),
                                           "pages\nw3\nw4 native_host_not_registered\nw5\nstatus\nquit\n")
            self.assertEqual(code, 0)
            self.assertEqual(len(self.made), 1)
            self.assertEqual(self.made[0]["dedicated_profile"], "/p")
            self.assertEqual(self.sessions[0].closes, [1])
            self.assertEqual(lines[0]["session"], "ready")
            self.assertEqual(lines[1]["pages"]["page_kinds"]["browser_internal"], 1)
            self.assertTrue(lines[1]["pages"]["only_internal_pages"])
            # Simulated evidence can never be a W3 PASS, even with the worker listed.
            self.assertEqual(lines[2]["W3"], "FAIL")
            self.assertEqual(lines[2]["checks"]["reason"], "evidence_not_labelled_windows")
            self.assertEqual(lines[2]["checks"]["worker_state"], "active")
            self.assertEqual(lines[-1], {"session": "closed", "commands": 5})
            evidence = [f for f in os.listdir(w.task_dir(root, "W3")) if f.startswith("evidence-")]
            self.assertEqual(len(evidence), 1)

    def test_w3_attempts_are_capped_and_hint_is_the_real_wake_path(self):
        with tempfile.TemporaryDirectory() as root:
            code, lines = self.run_session(self.args(root, [self.BLANK]), "w3\nw3\nw3\nw3\nquit\n")
            self.assertEqual(lines[0]["readiness"]["worker_state"], "not_observed")
            attempts = [l for l in lines if "W3" in l]
            self.assertEqual([a["W3"] for a in attempts], ["FAIL", "FAIL", "FAIL", "refused"])
            self.assertIn("chrome://extensions", attempts[0]["next"])
            self.assertIn("do not loop", attempts[2]["next"])
            self.assertEqual(attempts[3]["reason"], "w3_attempts_exhausted")
            self.assertEqual(len(self.made), 1)  # retries never relaunch Chrome

    def test_profile_in_use_stops_without_retry(self):
        busy = "The browser is already running for C:\\Users\\x\\profile. Use --isolated."
        with tempfile.TemporaryDirectory() as root:
            code, lines = self.run_session(self.args(root, [busy]), "w3\nquit\n")
            self.assertEqual(code, 2)
            self.assertEqual(lines[0]["readiness"]["reason"], "profile_in_use")
            self.assertIn("close ONLY", lines[1]["next"])
            self.assertEqual(self.sessions[0].closes, [1])
            self.assertNotIn("Users", json.dumps(lines))

    def test_c2_command_stores_evidence_in_the_same_browser(self):
        with tempfile.TemporaryDirectory() as root:
            _, lines = self.run_session(self.args(root, [self.BLANK + "\n" + self.SW]),
                                        "c2 breaker_open\nc2 nope\nquit\n")
            self.assertEqual(lines[1]["c2"], "breaker_open")
            self.assertEqual(lines[1]["status"], "FAIL")  # fake link state: circuit closed, 1 retry
            self.assertIn("40 s", lines[1]["when"])
            self.assertEqual(lines[2]["error"], "usage")
            stored = w.load_c2(root)
            self.assertEqual(stored["breaker_open"]["environment"], "simulated")
            self.assertEqual(stored["breaker_open"]["result"]["facts"]["worker_id"], "sw-1")
            self.assertEqual(len(self.made), 1)

    def test_unknown_commands_are_refused(self):
        with tempfile.TemporaryDirectory() as root:
            _, lines = self.run_session(self.args(root, [self.BLANK + "\n" + self.SW]),
                                        "navigate https://chatgpt.com\nw4 anything\nquit\n")
            self.assertEqual(lines[1]["error"], "unknown_command")
            self.assertEqual(lines[2]["error"], "usage")

    def test_session_is_bounded(self):
        self.assertEqual(w.SESSION_MAX_MINUTES, 480)
        ticks = iter([0.0, 0.0] + [10 ** 6] * 100)
        with tempfile.TemporaryDirectory() as root:
            args = self.args(root, [self.BLANK + "\n" + self.SW], clock=lambda: next(ticks))
            _, lines = self.run_session(args, "")
            self.assertIn({"session": "deadline_reached", "max_minutes": 5.0}, lines)

    def test_diagnose_passes_a_bounded_settle_window(self):
        args = w.build_parser().parse_args(["--root", "r", "diagnose", "--task", "W3", "--node", "n",
                                            "--entry", "e"])
        self.assertEqual(args.settle_seconds, 30.0)

    def test_control_file_ignores_commands_from_an_earlier_session(self):
        import threading
        import time as _time
        with tempfile.TemporaryDirectory() as root:
            control = os.path.join(root, "control.txt")
            with open(control, "w", encoding="utf-8") as handle:
                handle.write("w3\nw3\n")  # stale lines
            args = self.args(root, [self.BLANK + "\n" + self.SW], control_file=control)
            stop = threading.Event()
            lines = w._command_source(args, stop)
            with open(control, "a", encoding="utf-8") as handle:
                handle.write("pages\n")
            got = lines.get(timeout=5)
            stop.set()
            self.assertEqual(got, "pages")

    def test_w3_criteria_unchanged_for_new_worker_states(self):
        for state in ("not_observed", "suspended", "listed_unresponsive", "unavailable"):
            rep = report()
            rep["checks"]["service_worker"] = {"status": "not_listed", "worker_state": state}
            self.assertEqual(w.evaluate_diagnosis("W3", rep)[0], "FAIL")



class W1EvidenceTests(unittest.TestCase):
    """P0-C: a W1 FAIL must carry the failing test ids and the raw logs, so the root cause
    can be located from evidence instead of guessed."""

    OUT = ("test_a (tests.test_x.T.test_a) ... ok\n"
           "FAIL: test_b (tests.test_x.T.test_b)\n------\nAssertionError: secret text here\n"
           "ERROR: test_c (tests.test_y.U.test_c)\n"
           "Tests run: 3, failures: 1, errors: 1, skipped: 0\nSUITE: FAIL\n")

    def test_failing_ids_are_extracted_without_message_text(self):
        self.assertEqual(w.failing_tests(self.OUT), ["FAIL tests.test_x.T.test_b", "ERROR tests.test_y.U.test_c"])
        self.assertEqual(w.failing_tests("ERROR: setUpClass (tests.test_z.V)"),
                         ["ERROR tests.test_z.V.setUpClass"])
        self.assertEqual(w.failing_tests("nothing failed"), [])

    def test_w1_fail_records_ids_and_keeps_logs(self):
        import argparse
        with tempfile.TemporaryDirectory() as root, \
                patch.object(w, "run", side_effect=[(1, self.OUT), (1, self.OUT)]):
            fresh_batch(root)
            code = w.cmd_w1(argparse.Namespace(root=root, dist=True, simulate=True))
            self.assertEqual(code, 1)
            result = json.load(open(os.path.join(w.task_dir(root, "W1"), "result.json"), encoding="utf-8"))
            self.assertEqual(result["status"], "FAIL")
            self.assertEqual(result["checks"]["core_failing_tests"],
                             ["FAIL tests.test_x.T.test_b", "ERROR tests.test_y.U.test_c"])
            self.assertEqual(result["checks"]["dist_failing_tests"], result["checks"]["core_failing_tests"])
            self.assertNotIn("secret text", json.dumps(result))
            for name in ("w1-core-output.txt", "w1-dist-output.txt"):
                with open(os.path.join(w.task_dir(root, "W1"), name), encoding="utf-8") as handle:
                    self.assertIn("AssertionError", handle.read())



class ExtensionIdentityTests(unittest.TestCase):
    """ident checks the extension version (current candidate: 1.0.8) and exact permissions."""

    def write(self, root, **over):
        manifest = {"manifest_version": 3, "version": w.EXPECTED_EXTENSION_VERSION,
                    "permissions": ["nativeMessaging", "tabs", "storage"],
                    "host_permissions": ["https://chatgpt.com/*", "https://muse.ai/*"]}
        manifest.update(over)
        os.makedirs(root, exist_ok=True)
        raw = json.dumps(manifest).encode("utf-8")
        with open(os.path.join(root, "manifest.json"), "wb") as handle:
            handle.write(raw)
        return raw

    def test_candidate_two_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write(tmp)
            self.assertEqual(w.check_extension_identity(tmp), [])
            self.write(tmp, version="1.0.7")  # the candidate-7 extension is not candidate 8's
            self.assertEqual(w.check_extension_identity(tmp), ["extension_version_is_1.0.7"])
            self.write(tmp, permissions=["nativeMessaging", "tabs"])
            self.assertEqual(w.check_extension_identity(tmp), ["extension_permissions_differ"])
            self.write(tmp, permissions=["nativeMessaging", "tabs", "storage", "debugger"])
            self.assertEqual(w.check_extension_identity(tmp), ["extension_permissions_differ"])
            self.write(tmp, host_permissions=["<all_urls>"])
            self.assertEqual(w.check_extension_identity(tmp), ["ext_host_permissions_differ"])
            self.assertEqual(w.check_extension_identity(os.path.join(tmp, "none")),
                             ["extension_manifest_unreadable"])

    def test_loaded_copy_must_match_the_candidate_zip(self):
        import zipfile
        with tempfile.TemporaryDirectory() as tmp:
            raw = self.write(os.path.join(tmp, "ext"))
            zp = os.path.join(tmp, "c.zip")
            with zipfile.ZipFile(zp, "w") as zf:
                zf.writestr("transport/extension/manifest.json", raw + b" ")
            self.assertEqual(w.check_extension_identity(os.path.join(tmp, "ext"), zp),
                             ["ext_manifest_not_candidate"])

    def test_repository_extension_is_the_current_candidate_extension(self):
        self.assertEqual(w.check_extension_identity(os.path.join(w.REPO, "transport", "extension")), [])



class Candidate2BreakerTests(unittest.TestCase):
    """Candidate 2: Windows evidence for the P0-A breaker, judged from observed state only."""

    def sw(self, worker="sw-1", signal="native_host_not_registered", open_=True, reconnects=5,
           ports=6, opened=1, attempts=5):
        return {"status": "pass", "worker_id": worker, "host_signal": signal, "reconnect_attempts": attempts,
                "port_open_lines": ports, "circuit_open_lines": opened, "circuit_reset_lines": 1,
                "link_state": {"storage_available": True, "link_recorded": True, "circuit_open": open_,
                               "reconnects": reconnects, "confirmed_drops": 0}}

    def facts(self, **kw):
        return w.evaluate_c2("breaker_open", self.sw(**kw), {})[1]["facts"]

    def test_breaker_open_needs_five_retries_and_an_open_circuit(self):
        self.assertEqual(w.evaluate_c2("breaker_open", self.sw(), {})[0], "PASS")
        self.assertEqual(w.evaluate_c2("breaker_open", self.sw(open_=False, reconnects=3), {})[0], "FAIL")
        self.assertEqual(w.evaluate_c2("breaker_open", {"status": "not_listed"}, {})[0], "FAIL")

    def test_still_quiet_means_no_new_attempt_in_the_same_worker(self):
        prev = {"breaker_open": self.facts()}
        self.assertEqual(w.evaluate_c2("still_quiet", self.sw(), prev)[0], "PASS")
        self.assertEqual(w.evaluate_c2("still_quiet", self.sw(ports=7), prev)[0], "FAIL")  # infinite reconnect
        self.assertEqual(w.evaluate_c2("still_quiet", self.sw(), {})[0], "FAIL")

    def test_worker_restart_must_keep_the_breaker(self):
        prev = {"breaker_open": self.facts()}
        self.assertEqual(w.evaluate_c2("breaker_kept", self.sw(worker="sw-2"), prev)[0], "PASS")
        status, checks = w.evaluate_c2("breaker_kept", self.sw(worker="sw-1"), prev)
        self.assertEqual(checks["reasons"], ["worker_not_restarted"])
        status, checks = w.evaluate_c2("breaker_kept", self.sw(worker="sw-2", open_=False, reconnects=1), prev)
        self.assertEqual(checks["reasons"], ["breaker_lost_on_restart"])

    def test_reload_must_reset_the_breaker(self):
        prev = {"breaker_kept": self.facts(worker="sw-2")}
        self.assertEqual(w.evaluate_c2("breaker_reset", self.sw(worker="sw-3", open_=False, reconnects=1), prev)[0],
                         "PASS")
        self.assertEqual(w.evaluate_c2("breaker_reset", self.sw(worker="sw-3"), prev)[1]["reasons"],
                         ["breaker_not_reset"])
        self.assertEqual(w.evaluate_c2("breaker_reset", self.sw(worker="sw-2", open_=False, reconnects=0), prev)[1]
                         ["reasons"], ["extension_not_reloaded"])

    def test_link_confirmed_needs_real_host_communication(self):
        ok = self.sw(signal="native_host_connected", open_=False, reconnects=0, attempts=0, opened=0)
        self.assertEqual(w.evaluate_c2("link_confirmed", ok, {})[0], "PASS")
        port_only = self.sw(signal="no_signal", open_=False, reconnects=0, attempts=0, opened=0)
        self.assertEqual(w.evaluate_c2("link_confirmed", port_only, {})[0], "FAIL")
        storm = self.sw(signal="native_host_connected", open_=False, reconnects=0, attempts=3, opened=0)
        self.assertEqual(w.evaluate_c2("link_confirmed", storm, {})[0], "FAIL")

    def test_every_reason_code_is_storable_evidence(self):
        import inspect
        import re
        codes = re.findall(r'reasons.append\("([^"]+)"\)', inspect.getsource(w.evaluate_c2))
        self.assertGreaterEqual(len(codes), 8)
        for code in codes:
            self.assertEqual(w.find_evidence_leaks({"reasons": [code]}), [], code)

    def test_w4_gate_needs_every_check_and_never_passes_simulated(self):
        import argparse
        with tempfile.TemporaryDirectory() as root:
            fresh_batch(root)
            for name in w.C2_CHECKS:
                w.store_c2(root, name, "PASS", {"facts": {}}, simulate=True)
            self.assertEqual(w.cmd_w4_gate(argparse.Namespace(root=root, simulate=True)), 1)
            result = json.load(open(os.path.join(w.task_dir(root, "W4"), "result.json"), encoding="utf-8"))
            self.assertIn("missing:w4-4a", result["checks"]["problems"])  # five c2 PASS are not enough
            self.assertIn("not_windows:c2-breaker_open", result["checks"]["problems"])


class Candidate2TaskBookTests(unittest.TestCase):
    def book(self, name):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), name), encoding="utf-8") as handle:
            return handle.read()

    def test_candidate_eight_task_book_is_self_consistent(self):
        import re
        book = self.book("TASKBOOK.md")
        text = self.book("HANDOFF-HEADER-8.md.tmpl") + book
        # no older connection names, checkouts or work directories in the candidate-8 commands
        self.assertEqual(re.findall(r"--host-name com\.agentrelay\.host\.rc15(?!h)", text), [])
        self.assertEqual(re.findall(r"\$Root\\repo(?![8\w])", book), [])
        self.assertEqual(re.findall(r"cand[234567]?-(?:ext|install|src)", book), [])
        for n in range(19, 29):
            self.assertIn("| U%d |" % n, book, n)
        for needle in ("host_busy", "reply_already_consumed", "pages_confirmed", "dispatch.quarantine.json",
                       "不在日常浏览器开启 DevTools 调试端口", "reply_streaming",
                       "manual_recovery_required", "send_nonce", "reply_to_nonce", "duplicate nonce",
                       "run.py\" --skill-root $Cand recover", "out_of_order", "recovery_rejected"):
            self.assertIn(needle, book, needle)
        for needle in ("com.agentrelay.host.rc15h", "kiro/rc15-candidate-8", "rc15-candidate-8-d792db5.zip",
                       "0a24f8cf", "evidence\\c8\\", "$Root\\c8\\", "cand8-ext", "w4-gate", "w9-gate", "1.0.8",
                       "candidate8_zip_sha256_ok", "candidate7_zip_unchanged", "candidate6_zip_unchanged", "WinError 10054", "--help",
                       "Cloudflare", "BLOCKED", "### W15 ", "### W16 ", "授权当前聊天", "not_authorized", "U12",
                       "U13", "U18", "安全预检", "authorization_cancelled", "chat_identity_changed",
                       "UAT-00", "UAT-09", "dispatch_state_unknown"):
            self.assertIn(needle, text, needle)
        for n in range(10):
            self.assertIn("UAT-%02d" % n, book, n)
        for check in w.C2_CHECKS:
            self.assertIn("c2 " + check, text, check)
        for forbidden in ("自动点击", "绕过验证"):
            self.assertNotIn(forbidden, text)

    def test_candidate_seven_task_book_is_frozen(self):
        import make_handoff
        self.assertEqual(make_handoff.CANDIDATES["7"]["taskbook"], "TASKBOOK-7.md")
        self.assertEqual(make_handoff.main(["--candidate", "7", "--check"]), 0)
        self.assertIn("com.agentrelay.host.rc15g", self.book("TASKBOOK-7.md"))

    def test_candidate_six_task_book_is_frozen(self):
        import make_handoff
        self.assertEqual(make_handoff.CANDIDATES["6"]["taskbook"], "TASKBOOK-6.md")
        self.assertEqual(make_handoff.main(["--candidate", "6", "--check"]), 0)
        self.assertIn("com.agentrelay.host.rc15f", self.book("TASKBOOK-6.md"))

    def test_candidate_five_task_book_is_frozen(self):
        import make_handoff
        self.assertEqual(make_handoff.CANDIDATES["5"]["taskbook"], "TASKBOOK-5.md")
        self.assertEqual(make_handoff.main(["--candidate", "5", "--check"]), 0)
        self.assertIn("com.agentrelay.host.rc15e", self.book("TASKBOOK-5.md"))

    def test_candidate_four_task_book_is_frozen(self):
        import make_handoff
        self.assertEqual(make_handoff.CANDIDATES["4"]["taskbook"], "TASKBOOK-4.md")
        self.assertEqual(make_handoff.main(["--candidate", "4", "--check"]), 0)
        self.assertIn("com.agentrelay.host.rc15d", self.book("TASKBOOK-4.md"))

    def test_candidate_three_task_book_is_frozen(self):
        import make_handoff
        self.assertEqual(make_handoff.CANDIDATES["3"]["taskbook"], "TASKBOOK-3.md")
        self.assertEqual(make_handoff.main(["--candidate", "3", "--check"]), 0)
        self.assertIn("com.agentrelay.host.rc15c", self.book("TASKBOOK-3.md"))

    def test_candidate_two_task_book_is_frozen(self):
        import re
        import make_handoff
        self.assertEqual(make_handoff.CANDIDATES["2"]["taskbook"], "TASKBOOK-2.md")
        text = self.book("HANDOFF-HEADER-2.md.tmpl") + self.book("TASKBOOK-2.md")
        self.assertEqual(re.findall(r"host\.rc15(?![b\w])", self.book("TASKBOOK-2.md")), [])
        self.assertNotIn("kiro/rc15-devtools-executor", self.book("TASKBOOK-2.md"))
        self.assertEqual(re.findall(r"\$Root\\repo(?![2\w])", self.book("TASKBOOK-2.md")), [])
        for needle in ("com.agentrelay.host.rc15b", "kiro/rc15-candidate-2", "w4-gate", "--ext-dir", "1.0.3",
                       "adapter.py\" --skill-root $Cand health", "storage"):
            self.assertIn(needle, text, needle)
        for check in w.C2_CHECKS:
            self.assertIn("c2 " + check, text, check)
        for task, status in (("W0、W2、W3、W10、W13", "PASS"), ("W1", "FAIL")):
            self.assertIn(task, text)

    def test_candidate_one_record_is_frozen(self):
        import make_handoff
        self.assertEqual(make_handoff.CANDIDATES["1"]["taskbook"], "TASKBOOK-1.md")
        self.assertIn("kiro/rc15-devtools-executor", self.book("TASKBOOK-1.md"))
        self.assertIn("com.agentrelay.host.rc15", self.book("TASKBOOK-1.md"))



class _CandidateIntegrity:
    """Candidate artifacts describe each other exactly; the package matches what was approved."""
    CAND = FILE_LIST = DIFF = SUPERSEDES_SHA = None
    VERSION, REQUIRED = "1.0.3", "REQUIRED_FILES_CANDIDATE_2"

    def setUp(self):
        import make_handoff
        self.info_path = make_handoff.CANDIDATES[self.CAND]["info"]
        self.dir = os.path.dirname(self.info_path)
        if not os.path.exists(self.info_path):
            self.skipTest("candidate %s not built yet" % self.CAND)
        with open(self.info_path, encoding="utf-8") as handle:
            self.info = json.load(handle)
        self.zip = os.path.join(self.dir, self.info["zip_name"])
        sys.path.insert(0, os.path.join(w.REPO, "tests"))

    def manifest(self, path):
        import zipfile
        return json.loads(zipfile.ZipFile(path).read("MANIFEST.json"))["files"]

    def git_ready(self, commit):
        if not os.path.isdir(os.path.join(w.REPO, ".git")):
            self.skipTest("needs a Git checkout")
        present = subprocess.run(["git", "-C", w.REPO, "cat-file", "-e", commit + "^{commit}"], capture_output=True)
        if present.returncode != 0:
            self.skipTest("build commit not in this (shallow) clone; CI fetches full history")

    def test_hash_sidecar_info_and_harness_agree(self):
        import hashlib
        with open(self.zip, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
        self.assertEqual(digest, self.info["zip_sha256"])
        with open(self.zip + ".sha256", encoding="utf-8") as handle:
            self.assertEqual(handle.read().split()[0], digest)
        self.assertEqual(self.info["supersedes"]["zip_sha256"], self.SUPERSEDES_SHA)
        self.assertEqual((w.CANDIDATES[self.CAND]["zip"], w.CANDIDATES[self.CAND]["sha256"],
                          w.CANDIDATES[self.CAND]["build_commit"]),
                         (self.info["zip_name"], digest, self.info["freeze_commit"]))

    def test_package_check_identity_and_no_dev_content(self):
        import zipfile
        import check_package
        self.assertEqual(check_package.check_zip(self.zip, required=getattr(check_package, self.REQUIRED)), [])
        names = zipfile.ZipFile(self.zip).namelist()
        self.assertFalse([n for n in names if n.split("/")[0] in ("experimental", "candidate", ".git", ".github")])
        ext = json.loads(zipfile.ZipFile(self.zip).read("transport/extension/manifest.json"))
        self.assertEqual((ext["version"], sorted(ext["permissions"])),
                         (self.VERSION, list(w.EXPECTED_EXTENSION_PERMISSIONS)))

    def test_file_list_and_diff_match_the_manifests(self):
        files = self.manifest(self.zip)
        with open(os.path.join(self.dir, self.FILE_LIST), encoding="utf-8") as handle:
            rows = [line.rstrip("\n").split("\t") for line in handle if not line.startswith("#")]
        self.assertEqual({r[0]: r[1] for r in rows}, files)
        self.assertEqual(len(rows), self.info["manifest_file_count"])
        old = self.manifest(os.path.join(self.dir, self.info["supersedes"]["zip_name"]))
        with open(os.path.join(self.dir, self.DIFF), encoding="utf-8") as handle:
            diff = [line.rstrip("\n").split("\t") for line in handle if not line.startswith("#")]
        expect = sorted([("ADDED", p) for p in set(files) - set(old)] + [("REMOVED", p) for p in set(old) - set(files)]
                        + [("CHANGED", p) for p in set(files) & set(old) if files[p] != old[p]])
        self.assertEqual(sorted((r[0], r[1]) for r in diff), expect)

    def test_hold_disabled_and_not_verified(self):
        self.assertIn("HOLD", self.info["status"])
        self.assertIn("NOT A RELEASE", self.info["status"])
        self.assertEqual((self.info["executors_default"], self.info["poc_verified"]), ("disabled", False))
        self.assertEqual(self.info["mcp_evidence_authority"], "none")
        self.assertEqual(self.info["core_tests_inside_built_directory"]["failures"], 0)

    def test_handoff_is_current(self):
        import make_handoff
        self.assertEqual(make_handoff.main(["--candidate", self.CAND, "--check"]), 0)


class Candidate2IntegrityTests(_CandidateIntegrity, unittest.TestCase):
    CAND, FILE_LIST, DIFF = "2", "FILE-LIST-2.txt", "DIFF-1-TO-2.txt"
    SUPERSEDES_SHA = "6a1860bad80c42a54740f3a18d165d51faf02e1f641e823177e80a5587338280"

    def test_candidate_3_build_differs_only_by_the_approved_candidate_3_fixes(self):
        import build_dist
        self.git_ready(self.info["source_commit"])
        self.git_ready(w.CANDIDATES["3"]["build_commit"])
        at_build = dict(build_dist.release_paths(w.REPO, self.info["source_commit"]))
        at_c3 = dict(build_dist.release_paths(w.REPO, w.CANDIDATES["3"]["build_commit"]))
        self.assertEqual(set(at_c3), set(at_build))  # nothing added or removed
        self.assertEqual(sorted(p for p in at_c3 if at_c3[p] != at_build[p]), sorted(CANDIDATE_3_CHANGES))


CANDIDATE_3_CHANGES = ("install.py", "uninstall.py", "tests/test_console_encoding.py",
                       "tests/test_executor_supervision.py", "tests/test_health_read_only.py")


class Candidate3IntegrityTests(_CandidateIntegrity, unittest.TestCase):
    CAND, FILE_LIST, DIFF = "3", "FILE-LIST-3.txt", "DIFF-2-TO-3.txt"
    SUPERSEDES_SHA = "3ff3a4525a56ef0ec70585059fa7329d28a7d756391f38f596248c85bbfadb83"

    def test_candidate_4_build_differs_exactly_by_diff_3_to_4(self):
        import build_dist
        self.git_ready(self.info["source_commit"])
        self.git_ready(w.CANDIDATES["4"]["build_commit"])
        at3 = dict(build_dist.release_paths(w.REPO, self.info["source_commit"]))
        at4 = dict(build_dist.release_paths(w.REPO, w.CANDIDATES["4"]["build_commit"]))
        with open(os.path.join(self.dir, "DIFF-3-TO-4.txt"), encoding="utf-8") as handle:
            diff = {line.split("\t")[1] for line in handle if not line.startswith("#")}
        changed = {p for p in set(at3) | set(at4) if at3.get(p) != at4.get(p)} - {"MANIFEST.json"}
        self.assertEqual(changed, diff)

    def test_only_the_approved_files_differ_from_candidate_2(self):
        with open(os.path.join(self.dir, self.DIFF), encoding="utf-8") as handle:
            diff = [line.split("\t")[:2] for line in handle if not line.startswith("#")]
        self.assertEqual(sorted(p for status, p in diff), sorted(CANDIDATE_3_CHANGES))
        self.assertEqual({status for status, p in diff}, {"CHANGED"})

    def test_manifest_copy_is_the_one_inside_the_zip(self):
        import zipfile
        with open(os.path.join(self.dir, "MANIFEST-3.json"), "rb") as handle:
            self.assertEqual(handle.read(), zipfile.ZipFile(self.zip).read("MANIFEST.json"))

    def test_connection_name_and_extension_are_candidate_3(self):
        self.assertEqual(self.info["native_host_name_for_acceptance"], "com.agentrelay.host.rc15c")
        self.assertEqual(self.info["extension"]["version"], "1.0.3")
        self.assertTrue(self.info["extension_unchanged_from_candidate_2"])



class Candidate4IntegrityTests(_CandidateIntegrity, unittest.TestCase):
    CAND, FILE_LIST, DIFF = "4", "FILE-LIST-4.txt", "DIFF-3-TO-4.txt"
    SUPERSEDES_SHA = "3784b11b84f05dc7443caf371ed3c754357ad05c4ab1947bff5064eca511b915"
    VERSION, REQUIRED = "1.0.4", "REQUIRED_FILES_CANDIDATE_4"

    def test_candidate_5_build_differs_exactly_by_diff_4_to_5(self):
        import build_dist
        self.git_ready(self.info["source_commit"])
        self.git_ready(w.CANDIDATES["5"]["build_commit"])
        at4 = dict(build_dist.release_paths(w.REPO, self.info["source_commit"]))
        at5 = dict(build_dist.release_paths(w.REPO, w.CANDIDATES["5"]["build_commit"]))
        with open(os.path.join(self.dir, "DIFF-4-TO-5.txt"), encoding="utf-8") as handle:
            diff = {line.split("\t")[1] for line in handle if not line.startswith("#")}
        changed = {p for p in set(at4) | set(at5) if at4.get(p) != at5.get(p)} - {"MANIFEST.json"}
        self.assertEqual(changed, diff)

    def test_manifest_copy_is_the_one_inside_the_zip(self):
        import zipfile
        with open(os.path.join(self.dir, "MANIFEST-4.json"), "rb") as handle:
            self.assertEqual(handle.read(), zipfile.ZipFile(self.zip).read("MANIFEST.json"))

    def test_identity_permissions_and_popup(self):
        import zipfile
        self.assertEqual(self.info["native_host_name_for_acceptance"], "com.agentrelay.host.rc15d")
        self.assertEqual(self.info["new_permissions"], [])
        self.assertTrue(self.info["host_exe_unchanged_from_candidate_3"])
        names = zipfile.ZipFile(self.zip).namelist()
        for f in ("transport/extension/popup.html", "transport/extension/popup.js", "docs/AUTHORIZATION-MODEL.md",
                  "docs/USER-GUIDE-zh.md", "docs/USER-GUIDE-en.md"):
            self.assertIn(f, names)
        ext = json.loads(zipfile.ZipFile(self.zip).read("transport/extension/manifest.json"))
        self.assertEqual(ext["key"], json.loads(zipfile.ZipFile(os.path.join(self.dir, "rc15-candidate-3-2ae459d.zip"))
                                                 .read("transport/extension/manifest.json"))["key"])  # same extension id

class Candidate5IntegrityTests(_CandidateIntegrity, unittest.TestCase):
    CAND, FILE_LIST, DIFF = "5", "FILE-LIST-5.txt", "DIFF-4-TO-5.txt"
    SUPERSEDES_SHA = "88b2fe9e62f4135c6191ece2f1889d39ccdd67aaed1cb86b5cccb51d4e51b1c0"
    VERSION, REQUIRED = "1.0.5", "REQUIRED_FILES_CANDIDATE_5"

    def test_candidate_6_build_differs_exactly_by_diff_5_to_6(self):
        import build_dist
        self.git_ready(self.info["source_commit"])
        self.git_ready(w.CANDIDATES["6"]["build_commit"])
        at5 = dict(build_dist.release_paths(w.REPO, self.info["source_commit"]))
        at6 = dict(build_dist.release_paths(w.REPO, w.CANDIDATES["6"]["build_commit"]))
        with open(os.path.join(self.dir, "DIFF-5-TO-6.txt"), encoding="utf-8") as handle:
            diff = {line.split("\t")[1] for line in handle if not line.startswith("#")}
        changed = {p for p in set(at5) | set(at6) if at5.get(p) != at6.get(p)} - {"MANIFEST.json"}
        self.assertEqual(changed, diff)

    def test_manifest_copy_is_the_one_inside_the_zip(self):
        import zipfile
        with open(os.path.join(self.dir, "MANIFEST-5.json"), "rb") as handle:
            self.assertEqual(handle.read(), zipfile.ZipFile(self.zip).read("MANIFEST.json"))

    def test_identity_permissions_and_new_tests(self):
        import zipfile
        self.assertEqual(self.info["native_host_name_for_acceptance"], "com.agentrelay.host.rc15e")
        self.assertEqual(self.info["new_permissions"], [])
        self.assertTrue(self.info["host_exe_unchanged_from_candidate_4"])
        names = zipfile.ZipFile(self.zip).namelist()
        for f in ("tests/test_host_replay.py", "tests/test_live_identity.py", "transport/extension/popup.js"):
            self.assertIn(f, names)
        ext = json.loads(zipfile.ZipFile(self.zip).read("transport/extension/manifest.json"))
        self.assertEqual(ext["key"], json.loads(zipfile.ZipFile(os.path.join(self.dir, "rc15-candidate-4-88ae202.zip"))
                                                 .read("transport/extension/manifest.json"))["key"])  # same extension id


class Candidate6IntegrityTests(_CandidateIntegrity, unittest.TestCase):
    CAND, FILE_LIST, DIFF = "6", "FILE-LIST-6.txt", "DIFF-5-TO-6.txt"
    SUPERSEDES_SHA = "2bc51a1e10b488509f2736e5dd5925e9bc3ec2415d9a31be8e53363ff9b2b53e"
    VERSION, REQUIRED = "1.0.6", "REQUIRED_FILES_CANDIDATE_6"

    def test_candidate_7_build_differs_exactly_by_diff_6_to_7(self):
        import build_dist
        self.git_ready(self.info["source_commit"])
        self.git_ready(w.CANDIDATES["7"]["build_commit"])
        at6 = dict(build_dist.release_paths(w.REPO, self.info["source_commit"]))
        at7 = dict(build_dist.release_paths(w.REPO, w.CANDIDATES["7"]["build_commit"]))
        with open(os.path.join(self.dir, "DIFF-6-TO-7.txt"), encoding="utf-8") as handle:
            diff = {line.split("\t")[1] for line in handle if not line.startswith("#")}
        changed = {p for p in set(at6) | set(at7) if at6.get(p) != at7.get(p)} - {"MANIFEST.json"}
        self.assertEqual(changed, diff)

    def test_manifest_copy_is_the_one_inside_the_zip(self):
        import zipfile
        with open(os.path.join(self.dir, "MANIFEST-6.json"), "rb") as handle:
            self.assertEqual(handle.read(), zipfile.ZipFile(self.zip).read("MANIFEST.json"))

    def test_identity_permissions_and_new_tests(self):
        import zipfile
        self.assertEqual(self.info["native_host_name_for_acceptance"], "com.agentrelay.host.rc15f")
        self.assertEqual(self.info["new_permissions"], [])
        self.assertTrue(self.info["host_exe_unchanged_from_candidate_5"])
        names = zipfile.ZipFile(self.zip).namelist()
        for f in ("tests/grant_pause_harness.js", "tests/pause_content_harness.js", "tests/test_grant_pause.py",
                  "tests/test_host_integrity.py"):
            self.assertIn(f, names)
        ext = json.loads(zipfile.ZipFile(self.zip).read("transport/extension/manifest.json"))
        self.assertEqual(ext["key"], json.loads(zipfile.ZipFile(os.path.join(self.dir, "rc15-candidate-5-bf0f63d.zip"))
                                                 .read("transport/extension/manifest.json"))["key"])  # same extension id



class Candidate7IntegrityTests(_CandidateIntegrity, unittest.TestCase):
    CAND, FILE_LIST, DIFF = "7", "FILE-LIST-7.txt", "DIFF-6-TO-7.txt"
    SUPERSEDES_SHA = "bdf622835be450123b0d1b3cf8c2fe8751190ab8192a032fc0b6aac6597fa46f"
    VERSION, REQUIRED = "1.0.7", "REQUIRED_FILES_CANDIDATE_7"

    def test_candidate_8_build_differs_exactly_by_diff_7_to_8(self):
        import build_dist
        self.git_ready(self.info["source_commit"])
        self.git_ready(w.CANDIDATES["8"]["build_commit"])
        at7 = dict(build_dist.release_paths(w.REPO, self.info["source_commit"]))
        at8 = dict(build_dist.release_paths(w.REPO, w.CANDIDATES["8"]["build_commit"]))
        with open(os.path.join(self.dir, "DIFF-7-TO-8.txt"), encoding="utf-8") as handle:
            diff = {line.split("\t")[1] for line in handle if not line.startswith("#")}
        changed = {p for p in set(at7) | set(at8) if at7.get(p) != at8.get(p)} - {"MANIFEST.json"}
        self.assertEqual(changed, diff)

    def test_manifest_copy_is_the_one_inside_the_zip(self):
        import zipfile
        with open(os.path.join(self.dir, "MANIFEST-7.json"), "rb") as handle:
            self.assertEqual(handle.read(), zipfile.ZipFile(self.zip).read("MANIFEST.json"))

    def test_identity_permissions_and_new_tests(self):
        import zipfile
        self.assertEqual(self.info["native_host_name_for_acceptance"], "com.agentrelay.host.rc15g")
        self.assertEqual(self.info["new_permissions"], [])
        self.assertTrue(self.info["host_exe_unchanged_from_candidate_6"])
        names = zipfile.ZipFile(self.zip).namelist()
        for f in ("tests/test_consumption_race.py", "tests/test_advance_native.py"):
            self.assertIn(f, names)
        ext = json.loads(zipfile.ZipFile(self.zip).read("transport/extension/manifest.json"))
        self.assertEqual(ext["key"], json.loads(zipfile.ZipFile(os.path.join(self.dir, "rc15-candidate-6-5cd8cf5.zip"))
                                                 .read("transport/extension/manifest.json"))["key"])  # same extension id


class Candidate8IntegrityTests(_CandidateIntegrity, unittest.TestCase):
    CAND, FILE_LIST, DIFF = "8", "FILE-LIST-8.txt", "DIFF-7-TO-8.txt"
    SUPERSEDES_SHA = "c2c73a5b6ff5932e157e79303d62abed32508aa432e14c8d95c6f59a51380690"
    VERSION, REQUIRED = "1.0.8", "REQUIRED_FILES"

    def test_package_unchanged_since_the_build_commit(self):
        import build_dist
        self.git_ready(self.info["source_commit"])
        self.assertEqual(build_dist.release_paths(w.REPO, "HEAD"),
                         build_dist.release_paths(w.REPO, self.info["source_commit"]))

    def test_manifest_copy_is_the_one_inside_the_zip(self):
        import zipfile
        with open(os.path.join(self.dir, "MANIFEST-8.json"), "rb") as handle:
            self.assertEqual(handle.read(), zipfile.ZipFile(self.zip).read("MANIFEST.json"))

    def test_identity_permissions_and_new_tests(self):
        import zipfile
        self.assertEqual(self.info["approved_source_commit"], self.info["source_commit"])
        self.assertEqual(self.info["native_host_name_for_acceptance"], "com.agentrelay.host.rc15h")
        self.assertEqual(self.info["new_permissions"], [])
        self.assertTrue(self.info["host_exe_unchanged_from_candidate_7"])
        names = zipfile.ZipFile(self.zip).namelist()
        self.assertIn("tests/test_recovery_gate.py", names)
        ext = json.loads(zipfile.ZipFile(self.zip).read("transport/extension/manifest.json"))
        self.assertEqual(ext["key"], json.loads(zipfile.ZipFile(os.path.join(self.dir, "rc15-candidate-7-29e7e78.zip"))
                                                 .read("transport/extension/manifest.json"))["key"])  # same extension id

    def test_sha256sums_file(self):
        import hashlib
        with open(os.path.join(self.dir, "SHA256SUMS-8.txt"), encoding="utf-8") as handle:
            rows = [line.split("  ") for line in handle.read().splitlines()]
        self.assertEqual(rows[0][1], w.CANDIDATES["8"]["zip"])
        for digest, name in rows:
            with open(os.path.join(self.dir, name), "rb") as handle:
                self.assertEqual(hashlib.sha256(handle.read()).hexdigest(), digest, name)

class CandidateIdentityAndBatchTests(unittest.TestCase):
    """Audit items 1 and 5: W0, scan, ident and verdict are bound to ONE candidate and batch."""

    def test_pinned_identities_are_the_published_hashes(self):
        self.assertEqual(w.CANDIDATES["2"]["sha256"],
                         "3ff3a4525a56ef0ec70585059fa7329d28a7d756391f38f596248c85bbfadb83")
        self.assertEqual(w.CANDIDATES["1"]["sha256"],
                         "6a1860bad80c42a54740f3a18d165d51faf02e1f641e823177e80a5587338280")
        self.assertEqual(w.CANDIDATES["2"]["build_commit"], "b032ad3b6e17150f56525dfa425f2f830e2f4501")
        self.assertEqual(w.CANDIDATES["3"]["sha256"],
                         "3784b11b84f05dc7443caf371ed3c754357ad05c4ab1947bff5064eca511b915")
        self.assertEqual(w.CANDIDATES["3"]["build_commit"], "2ae459dd64e0eb122ca5931075e8de10877a7522")
        self.assertEqual(w.CANDIDATES["3"]["host_name"], "com.agentrelay.host.rc15c")
        self.assertEqual(w.CANDIDATES["4"]["sha256"],
                         "88b2fe9e62f4135c6191ece2f1889d39ccdd67aaed1cb86b5cccb51d4e51b1c0")
        self.assertEqual(w.CANDIDATES["4"]["build_commit"], "88ae202393c086bd68c10ce5e54ada18ad609e95")
        self.assertEqual(w.CANDIDATES["4"]["host_name"], "com.agentrelay.host.rc15d")
        self.assertEqual(w.CANDIDATES["5"]["sha256"],
                         "2bc51a1e10b488509f2736e5dd5925e9bc3ec2415d9a31be8e53363ff9b2b53e")
        self.assertEqual(w.CANDIDATES["5"]["build_commit"], "bf0f63d7f7bf2c721f5cd01f79a7be6e6e2acc79")
        self.assertEqual(w.CANDIDATES["5"]["host_name"], "com.agentrelay.host.rc15e")
        self.assertEqual(w.CANDIDATES["6"]["sha256"],
                         "bdf622835be450123b0d1b3cf8c2fe8751190ab8192a032fc0b6aac6597fa46f")
        self.assertEqual(w.CANDIDATES["6"]["build_commit"], "5cd8cf54d96aef7ac9a61f2ae4628fd54d082488")
        self.assertEqual(w.CANDIDATES["6"]["host_name"], "com.agentrelay.host.rc15f")
        self.assertEqual(w.CANDIDATES["7"]["sha256"],
                         "c2c73a5b6ff5932e157e79303d62abed32508aa432e14c8d95c6f59a51380690")
        self.assertEqual(w.CANDIDATES["7"]["build_commit"], "29e7e78ffdd38fb163f8df69062c1269491c4707")
        self.assertEqual(w.CANDIDATES["7"]["host_name"], "com.agentrelay.host.rc15g")
        self.assertEqual(w.CANDIDATES["8"]["sha256"],
                         "0a24f8cf457ef11faed34efa0cbdefc91ce280e8a7de8b047b32dc8b183d90f0")
        self.assertEqual(w.CANDIDATES["8"]["build_commit"], "d792db57efec7ecc9bc0b8661393edb458db07c6")
        self.assertEqual(w.CANDIDATES["8"]["host_name"], "com.agentrelay.host.rc15h")
        self.assertEqual(w.CURRENT_CANDIDATE, "8")
        self.assertEqual(len({c["host_name"] for c in w.CANDIDATES.values()}), 8)  # separate connection names

    def test_w0_checks_the_current_candidate_and_every_earlier_one_separately(self):
        facts = w.candidate_checks()
        self.assertIs(facts["candidate8_zip_sha256_ok"], True)
        self.assertIs(facts["candidate7_zip_unchanged"], True)
        self.assertIs(facts["candidate6_zip_unchanged"], True)
        self.assertIs(facts["candidate5_zip_unchanged"], True)
        self.assertIs(facts["candidate4_zip_unchanged"], True)
        self.assertIs(facts["candidate3_zip_unchanged"], True)
        self.assertIs(facts["candidate2_zip_unchanged"], True)
        self.assertIs(facts["candidate1_zip_unchanged"], True)
        self.assertEqual(sorted(facts), sorted(w.candidate_check_keys()))
        changed2 = dict(w.CANDIDATES["2"], sha256="0" * 64)
        with patch.dict(w.CANDIDATES, {"2": changed2}):
            self.assertIs(w.candidate_checks()["candidate2_zip_unchanged"], False)
        if w.local_commit(w.CANDIDATES["8"]["build_commit"]):
            self.assertIs(facts["build_commit_in_history"], True)
            self.assertIs(facts["package_unchanged_since_build"], True)
        changed = dict(w.CANDIDATES["1"], sha256="0" * 64)
        with patch.dict(w.CANDIDATES, {"1": changed}):
            self.assertIs(w.candidate_checks()["candidate1_zip_unchanged"], False)

    def test_w0_fails_when_candidate_one_original_changed(self):
        changed = dict(w.CANDIDATES["1"], sha256="0" * 64)
        with tempfile.TemporaryDirectory() as root, patch.dict(w.CANDIDATES, {"1": changed}):
            w.set_context(w.CURRENT_CANDIDATE, None)
            self.assertEqual(w.main(["--root", root, "--simulate", "env"]), 1)
            result = w.load_results(root)["W0"]
            self.assertEqual(result["status"], "FAIL")
            self.assertIs(result["checks"]["candidate1_zip_unchanged"], False)

    def test_batches_are_separate_and_never_overwritten(self):
        with tempfile.TemporaryDirectory() as root:
            first = fresh_batch(root)
            w.write_result(root, "W2", "FAIL", {"n": 1}, simulate=True)
            w.write_result(root, "W2", "PASS", {"n": 2}, simulate=True)
            attempts = [n for n in os.listdir(w.task_dir(root, "W2")) if n.startswith("attempt-")]
            self.assertEqual(len(attempts), 2)  # both attempts kept; result.json = latest
            self.assertEqual(w.load_results(root)["W2"]["checks"], {"n": 2})
            w.set_context(w.CURRENT_CANDIDATE, None)
            second = w.new_batch(root, now=datetime_after(1))
            self.assertNotEqual(first, second)
            self.assertIsNone(w.load_results(root)["W2"])      # a new batch starts empty
            w.set_context(w.CURRENT_CANDIDATE, first)
            self.assertEqual(w.load_results(root)["W2"]["batch"], first)

    def test_cross_day_resume_reads_the_same_batch(self):
        with tempfile.TemporaryDirectory() as root:
            batch = fresh_batch(root)
            w.write_result(root, "W12", "PASS", simulate=True)
            w.set_context(w.CURRENT_CANDIDATE, None)  # a new process on the next day, no --batch
            with patch.object(w, "today", return_value="20991231"):
                self.assertEqual(w.current_batch(root), batch)
                self.assertEqual(w.load_results(root)["W12"]["batch"], batch)

    def test_candidate_two_evidence_is_read_only_history(self):
        with tempfile.TemporaryDirectory() as root:
            w.set_context("2", None)
            try:
                for fn in (lambda: w.write_result(root, "W2", "PASS", {}, simulate=False),
                           lambda: w.store_attempt(root, "W9", "browser-check", "PASS", {}, simulate=False),
                           lambda: w.new_batch(root)):
                    with self.assertRaisesRegex(w.HarnessError, "candidate_2_evidence_is_historical_read_only"):
                        fn()
            finally:
                w.set_context(w.CURRENT_CANDIDATE, None)
            self.assertEqual(w.main(["--root", root, "--candidate", "2", "--simulate", "env"]), 4)
            self.assertFalse(os.path.exists(os.path.join(root, "evidence", "c2")))

    def test_candidate_two_batch_is_still_readable(self):
        with tempfile.TemporaryDirectory() as root:
            base = os.path.join(root, "evidence", "c2", "c2-20261203T102710Z")
            os.makedirs(os.path.join(base, "W1"))
            ident = w.CANDIDATES["2"]
            with open(os.path.join(base, "batch.json"), "w", encoding="utf-8") as handle:
                json.dump({"batch": "c2-20261203T102710Z", "candidate": "2", "zip_sha256": ident["sha256"],
                           "build_commit": ident["build_commit"]}, handle)
            with open(os.path.join(root, "evidence", "c2", "CURRENT"), "w", encoding="utf-8") as handle:
                handle.write("c2-20261203T102710Z\n")
            with open(os.path.join(base, "W1", "result.json"), "w", encoding="utf-8") as handle:
                json.dump({"task": "W1", "status": "PASS", "environment": "windows_real_chrome", "candidate": "2",
                           "zip_sha256": ident["sha256"], "batch": None}, handle)
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(w.main(["--root", root, "--candidate", "2", "verdict"]), 1)
            doc = json.loads(out.getvalue())
            self.assertEqual((doc["candidate"], doc["batch"], doc["tasks"]["W1"]),
                             ("2", "c2-20261203T102710Z", "UNBOUND_BATCH_RERUN"))
            # a candidate-3 batch id is refused for candidate 2 and vice versa
            for argv in (["--candidate", "2", "--batch", "c3-20261203T000000Z", "batch"],
                         ["--batch", "c2-20261203T102710Z", "batch"]):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(w.main(["--root", root] + argv), 4, argv)

    def test_candidate_one_evidence_is_read_only(self):
        with tempfile.TemporaryDirectory() as root:
            w.set_context("1", None)
            try:
                with self.assertRaises(w.HarnessError):
                    w.write_result(root, "W2", "PASS", {}, simulate=False)
            finally:
                w.set_context(w.CURRENT_CANDIDATE, None)
            self.assertEqual(w.main(["--root", root, "--candidate", "1", "--simulate", "env"]), 4)

    def test_tampered_batch_identity_is_refused(self):
        with tempfile.TemporaryDirectory() as root:
            batch = fresh_batch(root)
            path = os.path.join(w.batches_dir(root), batch, "batch.json")
            info = json.load(open(path, encoding="utf-8"))
            info["zip_sha256"] = w.CANDIDATES["1"]["sha256"]
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(info, handle)
            with self.assertRaisesRegex(w.HarnessError, "batch_identity_mismatch"):
                w.write_result(root, "W2", "PASS", simulate=True)

    def test_verdict_rejects_results_from_another_candidate_or_batch(self):
        identity = {"candidate": "8", "batch": "c8-20261203T000000Z", "zip_sha256": w.CANDIDATES["8"]["sha256"]}
        good = dict({"environment": "windows_real_chrome", "status": "PASS"}, **identity)
        results = {t: dict(good) for t in ("W0",) + w.TASKS}
        self.assertEqual(w.verdict(results, identity)[0], "ACCEPTED")
        for field, value in (("batch", "c8-20261202T000000Z"), ("zip_sha256", w.CANDIDATES["7"]["sha256"]),
                             ("candidate", "7")):
            bad = dict(results, W9=dict(good, **{field: value}))
            overall, rows = w.verdict(bad, identity)
            self.assertEqual((overall, dict(rows)["W9"]), ("NOT_ACCEPTED", "WRONG_CANDIDATE_OR_BATCH"))
        self.assertEqual(w.verdict(dict(results, W0=None), identity)[0], "NOT_ACCEPTED")
        self.assertEqual(w.verdict(results, identity, leaks=[("W1/x.txt", "email")])[0], "NOT_ACCEPTED")

    def test_ident_refuses_another_zip_or_host_name(self):
        with tempfile.TemporaryDirectory() as root:
            fresh_batch(root)
            bogus = os.path.join(root, "x.zip")
            open(bogus, "wb").write(b"not the candidate")
            self.assertEqual(w.main(["--root", root, "--simulate", "ident", "--install-dir", root, "--zip", bogus]), 4)
            real = os.path.join(w.REPO, "candidate", "rc15", w.CANDIDATES["8"]["zip"])
            for other in ("com.agentrelay.host.rc15", "com.agentrelay.host.rc15b", "com.agentrelay.host.rc15c",
                          "com.agentrelay.host.rc15d", "com.agentrelay.host.rc15e", "com.agentrelay.host.rc15f",
                          "com.agentrelay.host.rc15g"):
                self.assertEqual(w.main(["--root", root, "--simulate", "ident", "--install-dir", root, "--zip", real,
                                         "--host-name", other]), 4)
            older = os.path.join(w.REPO, "candidate", "rc15", w.CANDIDATES["7"]["zip"])
            self.assertEqual(w.main(["--root", root, "--simulate", "ident", "--install-dir", root, "--zip", older]), 4)

    def test_commands_that_open_a_second_browser_are_refused_for_candidate_two(self):
        with tempfile.TemporaryDirectory() as root:
            fresh_batch(root)
            for argv in (["diagnose", "--task", "W5", "--node", "n", "--entry", "e"],
                         ["soak", "--node", "n", "--entry", "e", "--profile", root],
                         ["w6-run", "--node", "n", "--entry", "e", "--profile", root, "--skill-root", root,
                          "--site", "chatgpt", "--samples", os.path.join(root, "s.jsonl")]):
                out = io.StringIO()
                with redirect_stdout(out):
                    self.assertEqual(w.main(["--root", root] + argv), 4, argv[0])
                self.assertIn("use_session_for_candidate_8", out.getvalue())

    def test_gated_tasks_cannot_be_recorded_as_pass_by_hand(self):
        with tempfile.TemporaryDirectory() as root:
            fresh_batch(root)
            for task in ("W1", "W4", "W7"):  # W0 is not even a choice of `record`
                self.assertEqual(w.main(["--root", root, "--simulate", "record", "--task", task,
                                         "--status", "PASS"]), 4, task)
            with self.assertRaises(SystemExit):
                w.build_parser().parse_args(["--root", root, "record", "--task", "W0", "--status", "PASS"])


def datetime_after(seconds):
    import datetime
    return datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=seconds)


class W4GateTests(unittest.TestCase):
    """Audit item 2: five c2 PASS can never cover a failed or missing 4a/4b."""

    IDENT = {"candidate": "8", "batch": "c8-20261203T000000Z", "zip_sha256": w.CANDIDATES["8"]["sha256"]}

    def run_(self, status="PASS", **over):
        body = dict({"status": status, "environment": "windows_real_chrome", "result": {}}, **self.IDENT)
        body.update(over)
        return body

    def full(self):
        attempts = {"w4-4a": [self.run_()],
                    "w4-4b": [self.run_(result={"host_signal": "native_host_connected"})]}
        for c in w.C2_CHECKS:
            attempts["c2-" + c] = [self.run_()]
        return attempts

    def test_all_good_passes(self):
        self.assertEqual(w.evaluate_w4_gate(self.full(), self.IDENT)[0], "PASS")

    def test_failed_or_missing_4a_4b_is_not_covered_by_c2(self):
        for kind in ("w4-4a", "w4-4b"):
            a = self.full()
            a[kind] = [self.run_("FAIL")]
            status, checks = w.evaluate_w4_gate(a, self.IDENT)
            self.assertEqual(status, "FAIL")
            self.assertIn("not_passed:" + kind, checks["problems"])
            a[kind] = []
            self.assertIn("missing:" + kind, w.evaluate_w4_gate(a, self.IDENT)[1]["problems"])

    def test_one_recovery_rerun_is_allowed_more_is_not(self):
        a = self.full()
        a["w4-4a"] = [self.run_("FAIL"), self.run_()]
        status, checks = w.evaluate_w4_gate(a, self.IDENT)
        self.assertEqual(status, "PASS")
        self.assertEqual(checks["history"]["w4-4a"], ["FAIL", "PASS"])  # the failure stays visible
        a["w4-4a"] = [self.run_("FAIL"), self.run_("FAIL"), self.run_()]
        self.assertIn("too_many_attempts:w4-4a", w.evaluate_w4_gate(a, self.IDENT)[1]["problems"])

    def test_reconnect_storm_on_4b_fails(self):
        storm = report(host="native_host_connected", attempts=4)
        self.assertEqual(w.evaluate_diagnosis("W4", storm, "native_host_connected")[0], "FAIL")
        a = self.full()
        a["w4-4b"] = [self.run_("FAIL", result={"host_signal": "native_host_connected"})]
        self.assertEqual(w.evaluate_w4_gate(a, self.IDENT)[0], "FAIL")

    def test_evidence_from_another_batch_or_not_windows_fails(self):
        a = self.full()
        a["c2-breaker_kept"] = [self.run_(batch="c8-20261202T000000Z")]
        self.assertIn("other_candidate_or_batch:c2-breaker_kept", w.evaluate_w4_gate(a, self.IDENT)[1]["problems"])
        a = self.full()
        a["w4-4a"] = [self.run_(environment="simulated")]
        self.assertIn("not_windows:w4-4a", w.evaluate_w4_gate(a, self.IDENT)[1]["problems"])

    def test_w4_diagnosis_never_writes_the_w4_result_directly(self):
        with tempfile.TemporaryDirectory() as root:
            fresh_batch(root)
            rep = report(env="simulated", host="native_host_not_registered")
            w.store_diagnosis(root, "W4", rep, "native_host_not_registered", simulate=True)
            names = os.listdir(w.task_dir(root, "W4"))
            self.assertNotIn("result.json", names)
            self.assertEqual(len([n for n in names if n.startswith("w4-4a-")]), 1)


class FullScanTests(unittest.TestCase):
    """Audit item 6: W7 and verdict scan every file of the batch, text logs included."""

    def test_w1_log_is_stored_redacted(self):
        with tempfile.TemporaryDirectory() as root:
            fresh_batch(root)
            name = w.save_log(root, "W1", "w1-core-output.txt",
                              "package dir: C:\\Users\\RUNNER~1\\AppData\\Local\\Temp\\x\n" +
                              os.path.join(os.path.expanduser("~"), "y") + "\n")
            text = open(os.path.join(w.task_dir(root, "W1"), name), encoding="utf-8").read()
            self.assertNotIn("RUNNER~1", text)
            self.assertEqual(w.find_text_leaks(text), [])
            self.assertEqual(w.scan_evidence(root), [])

    def test_text_scanner_finds_real_shapes_and_ignores_test_noise(self):
        for leak, kind in (("ghp_" + "a" * 36, "github_token"), ("AKIA" + "A" * 16, "aws_key"),
                           ("mail leo.smith@gmail.com", "email"), ("C:\\Users\\Leo\\x", "windows_user_path"),
                           ("Authorization: Bearer " + "x" * 30, "bearer_token"), ("Cookie: sid=1", "cookie_header"),
                           ("https://chatgpt.com/c/abc", "chat_url_path")):
            self.assertIn(kind, w.find_text_leaks("ok\n" + leak + "\n"), kind)
        noise = ("test_x (tests.test_y.T.test_x) ... ok\nalice@example.com\nkiro@users.noreply.github.com\n"
                 "Ran 425 tests in 248.9s\nOK\nC:\\Users\\<user>\\AppData\n")
        self.assertEqual(w.find_text_leaks(noise), [])

    def test_late_files_jsonl_and_unknown_types_are_covered(self):
        with tempfile.TemporaryDirectory() as root:
            fresh_batch(root)
            d = w.task_dir(root, "W14")
            with open(os.path.join(d, "w14-rounds.jsonl"), "w", encoding="utf-8") as handle:
                handle.write(json.dumps({"round": 1, "ok": True}) + "\n")
                handle.write(json.dumps({"round": 2, "cookie": "sid=abc"}) + "\n")  # produced after W12/W14
            open(os.path.join(d, "screen.png"), "wb").write(b"x")
            found = w.scan_evidence(root)
            self.assertIn(("W14/w14-rounds.jsonl", "credential"), found)
            self.assertIn(("W14/screen.png", "unexpected_file_type"), found)

    def test_verdict_rescans_even_after_a_clean_w7(self):
        with tempfile.TemporaryDirectory() as root:
            fresh_batch(root)
            for task in ("W0",) + w.TASKS:
                w.write_result(root, task, "PASS", simulate=True)
            with open(os.path.join(w.task_dir(root, "W12"), "late.txt"), "w", encoding="utf-8") as handle:
                handle.write("user leo.smith@gmail.com\n")
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(w.main(["--root", root, "verdict"]), 1)
            self.assertIn("LEAKS", out.getvalue())



class HandoffCommandTests(unittest.TestCase):
    """Audit item 7: every `py -3 <script> ...` command in a handoff names a real script and only
    options that script's real --help accepts (scripts from that candidate's ZIP or the repo).
    This class checks CODEX-HANDOFF-2 against the candidate-2 ZIP (historical)."""
    HANDOFF, CAND = "CODEX-HANDOFF-2.md", "2"
    # Candidate 2 ships the D15 defect ('%USERPROFILE%' in argparse help); fixed in candidate 3.
    EXPECTED_HELP_CRASHES = {"install.py", "uninstall.py"}

    LINE_RE = __import__("re").compile(r'py -3 (?:-m (\S+)|"?([^"\s]+\.py)"?)(.*)')

    def setUp(self):
        import zipfile
        here = os.path.dirname(os.path.abspath(__file__))
        self.text = Path(here, self.HANDOFF).read_text(encoding="utf-8")
        self.tmp = tempfile.TemporaryDirectory()
        self.src = os.path.join(self.tmp.name, "src")
        zipfile.ZipFile(os.path.join(w.REPO, "candidate", "rc15", w.CANDIDATES[self.CAND]["zip"])).extractall(self.src)

    def tearDown(self):
        self.tmp.cleanup()

    def resolve(self, script):
        rel = script.replace("\\", "/")
        for prefix in ("$Src/", "$Cand/"):
            if rel.startswith(prefix):
                return os.path.join(self.src, rel[len(prefix):]), "package"
        if rel.startswith("$"):
            return None, "unknown_variable"
        return os.path.join(w.REPO, rel), "repo"

    def help_text(self, path, sub):
        cmd = [sys.executable, path] + ([sub] if sub else []) + ["--help"]
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=60, cwd=self.src,
                              env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        return done.returncode, done.stdout + done.stderr

    def test_every_command_exists_and_uses_known_options(self):
        import re
        checked, problems = 0, []
        self.help_crashes = set()
        for line in self.text.splitlines():
            line = line.strip().lstrip("&").strip()
            m = self.LINE_RE.search(line)
            if not m or m.group(1):
                continue  # `py -3 -m unittest` / `--version` lines
            script, rest = m.group(2), m.group(3).split("#")[0].split("|")[0]
            path, where = self.resolve(script)
            if path is None or not os.path.isfile(path):
                problems.append(("missing_script", script))
                continue
            with open(path, encoding="utf-8") as handle:
                source = handle.read()
            if "argparse" not in source:
                # positional-only script (e.g. devtools_profile.py <dir>): no options may be passed
                problems.extend(("unknown_option", script, None, f)
                                for f in re.findall(r"(?<!\S)(--[a-z][a-z0-9-]*)", rest))
                checked += 1
                continue
            tokens = rest.split()
            # global options (e.g. --root X) come before the subcommand for w_harness.py
            sub = None
            j = 0
            while j < len(tokens):
                tok = tokens[j]
                if tok.startswith("-"):
                    j += 2 if j + 1 < len(tokens) and not tokens[j + 1].startswith("-") else 1
                    continue
                sub = tok
                break
            code, text = self.help_text(path, sub if sub and re.fullmatch(r"[a-z][a-z0-9_-]*", sub) else None)
            if code != 0:
                code, text = self.help_text(path, None)
            top_code, top = self.help_text(path, None)
            if top_code != 0:
                # --help itself crashes (known product defect, product frozen): read the declared options.
                self.help_crashes.add(os.path.basename(path))
                with open(path, encoding="utf-8") as handle:
                    top = " ".join(re.findall(r'add_argument\(\s*"(--[a-z][a-z0-9-]*)"', handle.read()))
            for flag in re.findall(r"(?<!\S)(--[a-z][a-z0-9-]*)", rest):
                if flag not in text and flag not in top:
                    problems.append(("unknown_option", script, sub, flag))
            checked += 1
        self.assertGreaterEqual(checked, 25)
        self.assertEqual(problems, [])
        self.assertEqual(self.help_crashes, self.EXPECTED_HELP_CRASHES)


class Handoff3CommandTests(HandoffCommandTests):
    """CODEX-HANDOFF-3 against the candidate-3 ZIP: every --help works (D15 fixed)."""
    HANDOFF, CAND, EXPECTED_HELP_CRASHES = "CODEX-HANDOFF-3.md", "3", set()


class Handoff4CommandTests(HandoffCommandTests):
    """CODEX-HANDOFF-4 against the candidate-4 ZIP."""
    HANDOFF, CAND, EXPECTED_HELP_CRASHES = "CODEX-HANDOFF-4.md", "4", set()


class Handoff5CommandTests(HandoffCommandTests):
    """CODEX-HANDOFF-5 against the candidate-5 ZIP."""
    HANDOFF, CAND, EXPECTED_HELP_CRASHES = "CODEX-HANDOFF-5.md", "5", set()


class Handoff6CommandTests(HandoffCommandTests):
    """CODEX-HANDOFF-6 against the candidate-6 ZIP."""
    HANDOFF, CAND, EXPECTED_HELP_CRASHES = "CODEX-HANDOFF-6.md", "6", set()


class Handoff7CommandTests(HandoffCommandTests):
    """CODEX-HANDOFF-7 against the candidate-7 ZIP."""
    HANDOFF, CAND, EXPECTED_HELP_CRASHES = "CODEX-HANDOFF-7.md", "7", set()


class Handoff8CommandTests(HandoffCommandTests):
    """CODEX-HANDOFF-8 against the candidate-8 ZIP."""
    HANDOFF, CAND, EXPECTED_HELP_CRASHES = "CODEX-HANDOFF-8.md", "8", set()



class UniqueEvidenceNameTests(unittest.TestCase):
    """Coarse clocks (Windows) can give two writes the same timestamp: never overwrite, never fail."""

    def test_same_timestamp_gets_a_new_name_in_order(self):
        with tempfile.TemporaryDirectory() as root:
            fresh_batch(root)
            with patch.object(w, "stamp", return_value="20261203T000000000000Z"):
                for n in range(5):
                    w.write_result(root, "W2", "FAIL", {"n": n}, simulate=True)
                    w.store_attempt(root, "W4", "w4-4a", "FAIL", {"n": n}, simulate=True)
            attempts = sorted(n for n in os.listdir(w.task_dir(root, "W2")) if n.startswith("attempt-"))
            self.assertEqual(len(attempts), 5)
            self.assertEqual([json.load(open(os.path.join(w.task_dir(root, "W2"), a)))["checks"]["n"]
                              for a in attempts], [0, 1, 2, 3, 4])
            self.assertEqual([a["result"]["n"] for a in w.load_attempts(root, "W4", "w4-4a")], [0, 1, 2, 3, 4])


if __name__ == "__main__":
    unittest.main()


class ControlledBrowserHarnessTests(unittest.TestCase):
    """W9 option A in the harness: connect sessions, snapshots, precise MCP kill, W9 gate. SIMULATED."""

    def setUp(self):
        import argparse
        import time as _time
        sys.path.insert(0, os.path.join(w.REPO, "experimental", "rc15-devtools"))
        import devtools_browser as b
        import fake_mcp
        from devtools_session import create_dedicated_profile
        from test_devtools_browser import CREATE, EXE, PID, PORT, SESSION, WS, FakePlatform, good_probe
        self.b, self.fake, self.PID = b, fake_mcp, PID
        self.tmp = tempfile.mkdtemp(prefix="rc15-w9-")
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "root")
        os.makedirs(self.root)
        fresh_batch(self.root)
        self.profile = b.verify_profile(create_dedicated_profile(os.path.join(self.tmp, "profile")))
        self.platform = FakePlatform(self.profile)
        with open(os.path.join(self.profile, b.PORT_FILE), "w", encoding="utf-8") as handle:
            handle.write("%d\n%s\n" % (PORT, WS))
        with open(os.path.join(self.profile, b.LEASE_NAME), "w", encoding="utf-8") as handle:
            json.dump({"schema": b.LEASE_SCHEMA, "session": SESSION, "pid": PID, "create": CREATE,
                       "exe": os.path.realpath(EXE), "exe_sha256": "f" * 64, "profile": self.profile,
                       "port": PORT, "ws_path": WS, "started": _time.time() - 5}, handle)
        self.ledger = {"records": 10}
        self.ns = argparse.Namespace
        self.common = dict(root=self.root, simulate=True, profile=self.profile, browser_platform=self.platform,
                           browser_probe=good_probe, extension_id=fake_mcp.EXT_ID, skill_root=None,
                           ledger_runner=self.ledger_runner)

    def ledger_runner(self, cmd, timeout=None):
        if "verify" in cmd:
            return 0, json.dumps({"records": self.ledger["records"], "problems": [], "ok": True})
        return 0, json.dumps({"uncertain": []})

    def args(self, **over):
        return self.ns(**dict(self.common, **over))

    def session_args(self, **over):
        from devtools_session import DevToolsSession
        pages = ("## Pages\n1: https://chatgpt.com/c/x [selected]\n2: https://muse.ai/x\n"
                 "## Extension Service Workers\nsw-1: chrome-extension://%s/background.js" % self.fake.EXT_ID)
        self.made, self.clients = [], []

        def make(node, entry, **kwargs):
            self.made.append(kwargs)

            def client():
                self.clients.append(self.fake.FakeClient(responses={"list_pages": self.fake.text(pages)}))
                return self.clients[-1]
            return DevToolsSession(node, entry, client_factory=client, sleep=lambda s: None,
                                   browser_verify=lambda p: self.b.verify(p, self.platform, self.common["browser_probe"]),
                                   **kwargs)
        now = [0.0]
        base = dict(self.common, node="node", entry="entry", headed=False, extension_dir=None, settle_seconds=5.0,
                    max_minutes=5.0, control_file=None, connect=True, session_factory=make,
                    clock=lambda: now[0], sleep=lambda sec: now.__setitem__(0, now[0] + sec))
        base.update(over)
        return self.ns(**base)

    def run_session(self, args, commands):
        out = io.StringIO()
        with patch.object(w.sys, "stdin", io.StringIO(commands)), redirect_stdout(out):
            code = w.cmd_session(args)
        return code, [json.loads(l) for l in out.getvalue().splitlines() if l.strip()]

    def quiet(self, fn, args):
        with redirect_stdout(io.StringIO()) as out:
            code = fn(args)
        return code, json.loads(out.getvalue().splitlines()[-1])

    def test_session_must_connect(self):
        with redirect_stdout(io.StringIO()) as out:
            code = w.main(["--root", self.root, "session", "--node", "n", "--entry", "e", "--profile", self.profile])
        self.assertEqual(code, 4)
        self.assertIn("candidate_8_session_needs_connect", out.getvalue())

    def test_connect_session_attaches_and_never_owns_the_browser(self):
        code, lines = self.run_session(self.session_args(), "browser w9-before\nbrowser w9-mcp-killed\nquit\n")
        self.assertEqual(code, 0)
        self.assertEqual(self.made, [{"browser_profile": self.profile}])
        snap = lines[1]
        self.assertEqual((snap["browser"], snap["status"]), ("w9-before", "PASS"))
        self.assertEqual(snap["result"]["source"], "session")
        self.assertEqual(snap["result"]["page_kinds"]["web_page"], 2)
        self.assertEqual(snap["result"]["identity"]["pid"], self.PID)
        self.assertEqual(lines[2]["error"], "usage")  # killed/after-relay never come from the session
        self.assertEqual(self.platform.terminated, [])
        self.assertEqual(len(w.load_attempts(self.root, "W9", "browser-w9-before")), 1)

    def test_connect_session_refuses_browser_options_and_unverified_browsers(self):
        code, lines = self.run_session(self.session_args(headed=True), "quit\n")
        self.assertEqual(code, 2)
        self.platform.procs[self.PID]["create"] = "other"
        code, lines = self.run_session(self.session_args(), "quit\n")
        self.assertEqual(code, 2)
        self.assertEqual(lines[0]["reason"], "browser_identity_unverified:browser_pid_reused")

    def test_reset_reverifies_a_restarted_browser(self):
        code, lines = self.run_session(self.session_args(), "pages\nreset\nstatus\nquit\n")
        self.assertEqual(lines[2]["session_state"], "ready")
        self.assertEqual(lines[2]["pages"]["page_kinds"]["web_page"], 2)
        self.assertEqual(len(self.clients), 2)  # reset ended MCP; the next call re-verified and respawned
        self.assertEqual(self.platform.terminated, [])

    def test_launch_session_has_no_browser_command(self):
        state = {"args": self.session_args(), "session": None, "connect": False}
        self.assertEqual(w.run_session_command(state, ["browser", "w9-before"])["refused"],
                         "browser_snapshot_needs_connect_session")

    def test_browser_status_is_cli_only_for_mcp_down_labels(self):
        with self.assertRaises(w.HarnessError):
            w.cmd_browser_status(self.args(label="w9-before"))
        code, out = self.quiet(w.cmd_browser_status, self.args(label="w9-mcp-killed"))
        self.assertEqual(code, 0)
        self.assertEqual(out["result"]["source"], "cli")
        self.assertEqual(out["result"]["mcp_clients"], 0)
        self.assertNotIn(self.tmp, json.dumps(out))  # digests and numbers only
        self.platform.procs[self.PID]["cmdline"] = "chrome --user-data-dir=" + self.profile  # no session switch
        code, out = self.quiet(w.cmd_browser_status, self.args(label="check"))
        self.assertEqual((code, out["result"]["reason"]), (1, "browser_session_mismatch"))

    def test_mcp_kill_targets_only_mcp_attached_to_this_browser(self):
        self.platform.clients = [(501, "node.exe"), (502, "python.exe"), (self.PID, "chrome.exe")]
        code, out = self.quiet(w.cmd_mcp_kill, self.args())
        self.assertEqual((code, out["killed"]), (0, 1))
        self.assertEqual(self.platform.terminated, [501])
        self.platform.clients = []
        code, out = self.quiet(w.cmd_mcp_kill, self.args())
        self.assertEqual((code, out["mcp_kill"]), (1, "no_mcp_attached"))
        self.platform.procs[self.PID]["create"] = "reused"
        code, out = self.quiet(w.cmd_mcp_kill, self.args())
        self.assertEqual((code, out["reason"]), (2, "browser_pid_reused"))
        self.assertEqual(self.platform.terminated, [501])

    def test_w9_pass_cannot_be_typed_in(self):
        with self.assertRaises(w.HarnessError):
            w.cmd_record(self.ns(root=self.root, task="W9", status="PASS", note="", simulate=True))

    # --- the gate, on synthetic attempt bodies (pure function) ---------------------------------
    def snaps(self, change=None):
        change = change or {}
        ident = {"pid": 7, "create_digest": "a" * 12, "session_digest": "b" * 12, "chrome_sha256_12": "c" * 12,
                 "port": 5}
        base = dict(w.identity_fields(), environment="windows_real_chrome", status="PASS")

        def snap(t, label, source, mcp, records, **extra):
            res = dict({"label": label, "source": source, "verified": True, "identity": dict(ident),
                        "mcp_clients": mcp, "devtools_clients": mcp, "browser_processes": 1,
                        "ledger": {"ledger_ok": True, "ledger_records": records, "ledger_problems": 0,
                                   "uncertain": 0}}, **extra)
            return dict(base, recorded_utc="2026-12-03T10:0%d:00+00:00" % t, result=res)
        out = {"w9-before": [snap(1, "w9-before", "session", 1, 4, page_kinds={"web_page": 2}, session_spawns=1)],
               "w9-mcp-killed": [snap(3, "w9-mcp-killed", "cli", 0, 6)],
               "w9-after-relay": [snap(4, "w9-after-relay", "cli", 0, 16)],
               "w9-after-mcp-restart": [snap(5, "w9-after-mcp-restart", "session", 1, 16,
                                             page_kinds={"web_page": 2}, session_spawns=2)]}
        kills = [dict(base, recorded_utc="2026-12-03T10:02:00+00:00", result={"killed": 1})]
        for (label, key), value in change.items():
            if key == "recorded_utc":
                out[label][-1][key] = value
            elif key == "identity_pid":
                out[label][-1]["result"]["identity"]["pid"] = value
            else:
                out[label][-1]["result"][key] = value
        return out, kills

    def gate(self, change=None, sent=6, replied=6, kills=None):
        snaps, default_kills = self.snaps(change)
        return w.evaluate_w9(snaps, default_kills if kills is None else kills, w.identity_fields(), sent, replied)

    def test_every_refusal_and_problem_code_passes_the_evidence_scan(self):
        import re
        sources = [Path(w.REPO, "experimental", "rc15-devtools", "devtools_browser.py").read_text(encoding="utf-8"),
                   Path(w.__file__).read_text(encoding="utf-8")]
        codes = set()
        for text in sources:
            codes |= set(re.findall(r'_refuse\("([^"]+)"\)', text))
            codes |= set(re.findall(r'problems\.append\("([a-z0-9_]+)', text))
        self.assertGreater(len(codes), 30)
        for code in codes:
            self.assertEqual(w.find_evidence_leaks({"reason": code + ":w9-after-mcp-restart"}), [], code)

    def test_w9_gate_passes_only_the_full_procedure(self):
        status, checks = self.gate()
        self.assertEqual((status, checks["problems"]), ("PASS", []))
        self.assertEqual(checks["ledger_records"], [4, 6, 16, 16])

    def test_w9_gate_failures(self):
        cases = [
            ({("w9-after-mcp-restart", "identity_pid"): 8}, "browser_identity_changed"),
            ({("w9-mcp-killed", "mcp_clients"): 1}, "mcp_attached:w9-mcp-killed"),
            ({("w9-after-relay", "mcp_clients"): 1}, "mcp_attached:w9-after-relay"),
            ({("w9-before", "mcp_clients"): 0}, "mcp_not_attached_before"),
            ({("w9-after-mcp-restart", "mcp_clients"): 2}, "mcp_not_reattached_once"),
            ({("w9-after-mcp-restart", "session_spawns"): 1}, "mcp_not_restarted"),
            ({("w9-after-mcp-restart", "browser_processes"): 2}, "browser_count_not_1:w9-after-mcp-restart"),
            ({("w9-after-mcp-restart", "page_kinds"): {"web_page": 1}}, "test_tabs_not_kept"),
            ({("w9-after-relay", "ledger"): {"ledger_ok": True, "ledger_records": 6, "uncertain": 0}},
             "relay_stalled_while_mcp_down"),
            ({("w9-after-mcp-restart", "ledger"): {"ledger_ok": True, "ledger_records": 17, "uncertain": 0}},
             "ledger_changed_by_mcp_restart"),
            ({("w9-after-relay", "ledger"): {"ledger_ok": False, "ledger_records": 16, "uncertain": 0}},
             "ledger_not_clean:w9-after-relay"),
            ({("w9-after-relay", "ledger"): {"ledger_ok": True, "ledger_records": 16, "uncertain": 1}},
             "ledger_not_clean:w9-after-relay"),
            ({("w9-mcp-killed", "source"): "session"}, "wrong_source:w9-mcp-killed"),
            ({("w9-before", "verified"): False}, "browser_not_verified:w9-before"),
            ({("w9-before", "recorded_utc"): "2026-12-03T10:09:00+00:00"}, "snapshots_out_of_order"),
        ]
        for change, problem in cases:
            status, checks = self.gate(change)
            self.assertEqual(status, "FAIL", problem)
            self.assertIn(problem, checks["problems"])
        self.assertIn("relay_not_6_sent_6_replied", self.gate(sent=5)[1]["problems"])
        self.assertIn("mcp_kill_missing", self.gate(kills=[])[1]["problems"])
        snaps, kills = self.snaps()
        del snaps["w9-after-relay"]
        self.assertIn("missing:w9-after-relay", w.evaluate_w9(snaps, kills, w.identity_fields(), 6, 6)[1]["problems"])
        snaps, kills = self.snaps()
        snaps["w9-before"][-1]["environment"] = "simulated"
        self.assertIn("not_windows:w9-before", w.evaluate_w9(snaps, kills, w.identity_fields(), 6, 6)[1]["problems"])

    def test_w9_gate_end_to_end_simulated_is_never_a_pass(self):
        """Real commands, fake OS: the simulated label alone keeps W9 from passing."""
        os.makedirs(os.path.join(self.tmp, "orchestrator"), exist_ok=True)
        Path(self.tmp, "orchestrator", "file_log.py").write_text("", encoding="utf-8")
        code, _ = self.run_session(self.session_args(skill_root=self.tmp), "browser w9-before\nquit\n")
        self.assertEqual(code, 0)
        self.platform.clients = [(501, "node.exe")]
        self.quiet(w.cmd_mcp_kill, self.args())
        self.platform.clients = []
        self.quiet(w.cmd_browser_status, self.args(label="w9-mcp-killed", skill_root=self.tmp))
        self.ledger["records"] = 22
        self.quiet(w.cmd_browser_status, self.args(label="w9-after-relay", skill_root=self.tmp))
        code, out = self.quiet(w.cmd_w9_gate, self.args(sent=6, replied=6))
        self.assertEqual(out["W9"], "FAIL")
        self.assertIn("missing:w9-after-mcp-restart", out["checks"]["problems"])
        self.assertIn("not_windows:w9-before", out["checks"]["problems"])


class IdentCommandTests(unittest.TestCase):
    """`ident` end to end on the real Candidate 2 ZIP: its evidence must pass the leak scan
    (a 33-character key used to make every real run stop with evidence_leak)."""

    def run_ident(self, mutate=None):
        import argparse
        import zipfile
        zp = os.path.join(w.REPO, "candidate", "rc15", w.CANDIDATES["8"]["zip"])
        with tempfile.TemporaryDirectory() as tmp:
            root, inst = os.path.join(tmp, "root"), os.path.join(tmp, "cand2-install")
            os.makedirs(root)
            fresh_batch(root)
            with zipfile.ZipFile(zp) as zf:
                zf.extractall(inst)
            with open(os.path.join(inst, "install-manifest.json"), "w", encoding="utf-8") as handle:
                json.dump({"host_name": "com.agentrelay.host.rc15h", "dest_dir": inst}, handle)
            ext = os.path.join(inst, "transport", "extension")
            if mutate:
                mutate(inst)
            args = argparse.Namespace(root=root, simulate=True, install_dir=inst, zip=zp,
                                      host_name=None, ext_dir=ext)  # default: the candidate's own name
            with redirect_stdout(io.StringIO()) as out:
                code = w.cmd_ident(args)
            stored = [f for f in os.listdir(w.task_dir(root, "W0")) if f.startswith("identity-")]
            return code, json.loads(out.getvalue()), stored

    def test_matching_install_passes_and_is_stored(self):
        code, out, stored = self.run_ident()
        self.assertEqual((code, out["identity"]), (0, "PASS"), out)
        self.assertTrue(out["checks"]["install_dir_not_rc14"])
        self.assertEqual(len(stored), 1)

    def test_failing_install_is_reported_not_refused(self):
        def mutate(inst):
            path = os.path.join(inst, "transport", "extension", "manifest.json")
            with open(path, "rb") as handle:
                data = json.loads(handle.read())
            data["host_permissions"] = ["<all_urls>"]
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(data, handle)
        code, out, stored = self.run_ident(mutate)
        self.assertEqual((code, out["identity"]), (1, "FAIL"))
        self.assertIn("ext_host_permissions_differ", out["checks"]["extension_identity_problems"])
        self.assertIn("loaded:ext_manifest_not_candidate", out["checks"]["extension_identity_problems"])
        self.assertEqual(len(stored), 1)


class BatchBindingTests(unittest.TestCase):
    """The batch a process resolves (explicit --batch or CURRENT) is the batch stamped into every
    record it writes. Before the fix, CURRENT was read for the directory but identity_fields()
    stamped "batch": null, so gates and verdict compared against nothing."""

    HARNESS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "w_harness.py")

    def setUp(self):
        import datetime
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        t0 = datetime.datetime(2026, 12, 3, 10, 0, 0, tzinfo=datetime.timezone.utc)
        w.set_context(w.CURRENT_CANDIDATE, None)
        self.a = w.new_batch(self.root, now=t0)
        w.set_context(w.CURRENT_CANDIDATE, None)
        self.b = w.new_batch(self.root, now=t0 + datetime.timedelta(seconds=1))  # CURRENT -> b
        w.set_context(w.CURRENT_CANDIDATE, None)

    def tearDown(self):
        w.set_context(w.CURRENT_CANDIDATE, None)
        self.tmp.cleanup()

    def cli(self, *args):
        done = subprocess.run([sys.executable, self.HARNESS, "--root", self.root, "--simulate", *args],
                              capture_output=True, text=True, timeout=120,
                              env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        return done.returncode, done.stdout + done.stderr

    def records(self, batch, task):
        base = os.path.join(w.batches_dir(self.root), batch, task)
        if not os.path.isdir(base):
            return []
        out = []
        for name in sorted(os.listdir(base)):
            with open(os.path.join(base, name), encoding="utf-8") as handle:
                out.append((name, json.load(handle)))
        return out

    def test_implicit_current_is_stamped_into_the_record(self):
        code, out = self.cli("record", "--task", "W2", "--status", "FAIL", "--note", "implicit")
        self.assertEqual(code, 0, out)
        recs = self.records(self.b, "W2")
        self.assertEqual({r["batch"] for _, r in recs}, {self.b})  # was None before the fix
        self.assertEqual(self.records(self.a, "W2"), [])

    def test_explicit_batch_wins_over_current(self):
        code, out = self.cli("--batch", self.a, "record", "--task", "W2", "--status", "FAIL", "--note", "explicit")
        self.assertEqual(code, 0, out)
        self.assertEqual({r["batch"] for _, r in self.records(self.a, "W2")}, {self.a})
        self.assertEqual(self.records(self.b, "W2"), [])
        code, out = self.cli("--batch", "c8-20990101T000000Z", "record", "--task", "W2", "--status", "FAIL")
        self.assertEqual(code, 4)
        self.assertIn("batch_identity_missing", out)

    def test_in_process_attempt_and_result_writers_bind_before_stamping(self):
        w.store_attempt(self.root, "W9", "browser-check", "FAIL", {"verified": False}, simulate=True)
        self.assertEqual(w.ACTIVE["batch"], self.b)
        w.set_context(w.CURRENT_CANDIDATE, None)
        w.write_result(self.root, "W2", "FAIL", {}, "x", simulate=True)
        self.assertEqual({r["batch"] for _, r in self.records(self.b, "W9") + self.records(self.b, "W2")},
                         {self.b})
        w.set_context(w.CURRENT_CANDIDATE, None)
        with self.assertRaises(w.HarnessError) as ctx:
            w.identity_fields()  # never stamps null
        self.assertEqual(str(ctx.exception), "batch_not_bound")

    def test_a_running_process_stays_in_its_batch_when_another_starts_a_new_one(self):
        import datetime
        w.write_result(self.root, "W3", "FAIL", {}, "before", simulate=True)  # binds this process to b
        self.assertEqual(w.ACTIVE["batch"], self.b)
        code, out = self.cli("env")  # another process: new batch, CURRENT moves
        newest = json.loads(out.strip().splitlines()[-1])["batch"]
        self.assertNotEqual(newest, self.b)
        with open(os.path.join(w.batches_dir(self.root), "CURRENT"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().strip(), newest)
        w.write_result(self.root, "W3", "FAIL", {}, "after", simulate=True)
        notes = [r.get("notes") for n, r in self.records(self.b, "W3") if n.startswith("attempt-")]
        self.assertEqual(notes, ["before", "after"])
        self.assertEqual(self.records(newest, "W3"), [])

    def test_parallel_processes_write_into_one_batch_without_overwriting(self):
        procs = [subprocess.Popen([sys.executable, self.HARNESS, "--root", self.root, "--simulate", "record",
                                   "--task", "W5", "--status", "FAIL", "--note", "p%d" % i],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1")) for i in range(8)]
        for p in procs:
            p.communicate(timeout=120)
            self.assertEqual(p.returncode, 0)
        attempts = [r for n, r in self.records(self.b, "W5") if n.startswith("attempt-")]
        self.assertEqual(sorted(r["notes"] for r in attempts), sorted("p%d" % i for i in range(8)))
        self.assertEqual({r["batch"] for r in attempts}, {self.b})

    def test_current_is_replaced_atomically_while_readers_resolve_it(self):
        import threading
        import time as _time
        stop, seen, errors = threading.Event(), set(), []

        def reader():
            while not stop.is_set():
                try:
                    seen.add(w._read_current(self.root))
                except Exception as error:  # a partial or missing CURRENT would land here
                    errors.append(repr(error))
                _time.sleep(0.001)  # real readers open CURRENT once per command, not in a hot loop
        threads = [threading.Thread(target=reader, daemon=True) for _ in range(3)]
        for t in threads:
            t.start()
        try:
            for i in range(100):
                w._write_current(self.root, self.a if i % 2 else self.b)
        finally:
            stop.set()  # never leave readers spinning (a failure here once hung the Windows suite)
            for t in threads:
                t.join(timeout=30)
        self.assertEqual(errors, [])
        self.assertLessEqual(seen, {self.a, self.b})

    def test_recovery_on_a_later_date_uses_the_same_batch(self):
        w.write_result(self.root, "W6", "FAIL", {}, "day 1", simulate=True)
        w.set_context(w.CURRENT_CANDIDATE, None)  # a new process on the next day
        with patch.object(w, "today", return_value="20261205"):
            w.write_result(self.root, "W6", "FAIL", {}, "day 3", simulate=True)
            self.assertEqual(w.load_results(self.root)["W6"]["notes"], "day 3")
        self.assertEqual([r["notes"] for n, r in self.records(self.b, "W6") if n.startswith("attempt-")],
                         ["day 1", "day 3"])
        self.assertFalse(os.path.exists(os.path.join(self.root, "evidence", "20261205")))

    def test_verdict_checks_the_bound_batch_and_flags_unbound_history(self):
        good = {"environment": "windows_real_chrome", "status": "PASS", "candidate": "8",
                "zip_sha256": w.CANDIDATES["8"]["sha256"]}
        results = {t: dict(good, batch=self.b) for t in ("W0",) + w.TASKS}
        results["W1"] = dict(good, batch=None)        # written before the fix
        results["W2"] = dict(good, batch=self.a)      # another batch's record
        overall, rows = w.verdict(results, {"candidate": "8", "zip_sha256": good["zip_sha256"], "batch": self.b})
        rows = dict(rows)
        self.assertEqual(overall, "NOT_ACCEPTED")
        self.assertEqual((rows["W0"], rows["W1"], rows["W2"], rows["W3"]),
                         ("PASS", "UNBOUND_BATCH_RERUN", "WRONG_CANDIDATE_OR_BATCH", "PASS"))

    def test_verdict_command_without_batch_binds_current(self):
        code, out = self.cli("verdict")
        doc = json.loads(out[out.index("{"):])
        self.assertEqual(doc["batch"], self.b)  # was null: identity compared against nothing

    def test_history_is_kept_byte_for_byte(self):
        legacy_dir = os.path.join(w.batches_dir(self.root), self.b, "W1")
        os.makedirs(legacy_dir)
        legacy = json.dumps({"task": "W1", "status": "PASS", "batch": None}).encode()
        with open(os.path.join(legacy_dir, "attempt-20261203T103000000000Z-000.json"), "wb") as handle:
            handle.write(legacy)
        c1 = os.path.join(self.root, "evidence", "20261130", "W2")
        os.makedirs(c1)
        with open(os.path.join(c1, "result.json"), "wb") as handle:
            handle.write(b'{"task": "W2", "status": "PASS"}')
        self.cli("record", "--task", "W1", "--status", "FAIL", "--note", "rerun")
        self.cli("--batch", self.a, "record", "--task", "W1", "--status", "FAIL", "--note", "other")
        with open(os.path.join(legacy_dir, "attempt-20261203T103000000000Z-000.json"), "rb") as handle:
            self.assertEqual(handle.read(), legacy)
        with open(os.path.join(c1, "result.json"), "rb") as handle:
            self.assertEqual(handle.read(), b'{"task": "W2", "status": "PASS"}')
        self.assertEqual(len([n for n, _ in self.records(self.b, "W1") if n.startswith("attempt-")]), 2)
