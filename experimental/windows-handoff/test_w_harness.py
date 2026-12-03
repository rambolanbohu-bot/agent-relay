"""w_harness logic, tested on any OS. These tests are SIMULATED and prove nothing about Windows."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import w_harness as w  # noqa: E402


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
            code = w.main(["--root", root, "record", "--task", "W2", "--status", "PASS"])
            self.assertEqual(code, 4)
            self.assertFalse(os.path.exists(os.path.join(root, "evidence")))

    def test_simulated_results_never_count_as_acceptance(self):
        with tempfile.TemporaryDirectory() as root:
            for task in w.TASKS:
                w.write_result(root, task, "PASS", simulate=True)
            results = w.load_results(root)
            self.assertEqual({r["environment"] for r in results.values()}, {"simulated"})
            overall, rows = w.verdict(results)
            self.assertEqual(overall, "NOT_ACCEPTED")
            self.assertEqual({s for _, s in rows}, {"NOT_WINDOWS"})


class VerdictTests(unittest.TestCase):
    def results(self, **over):
        base = {t: {"environment": "windows_real_chrome", "status": "PASS"} for t in w.TASKS}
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
            with self.assertRaises(w.HarnessError):
                w.task_dir(root, "W99")
            with self.assertRaises(w.HarnessError):
                w.write_result(root, "W1", "MAYBE", simulate=True)

    def test_leaky_evidence_is_refused(self):
        with tempfile.TemporaryDirectory() as root:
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
        self.assertEqual(len(w.TASKS), 14)

    def test_parse_counts(self):
        text = "x\nTests run: 327, failures: 0, errors: 0, skipped: 7\nSUITE: PASS"
        self.assertEqual(w.parse_unittest_counts(text), {"run": 327, "failures": 0, "errors": 0, "skipped": 7})
        self.assertIsNone(w.parse_unittest_counts("nothing"))


if __name__ == "__main__":
    unittest.main()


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
        for task in w.TASKS:
            self.assertIn("### %s " % task, text)
        for needle in ("com.agentrelay.host.rc15", "不覆盖用户已有的 RC14", "HOLD", "测试账号",
                       "2 小时", "NOT_ACCEPTED", "git merge-base --is-ancestor"):
            self.assertIn(needle, text, needle)

    def test_every_task_appears_in_the_execution_order(self):
        import make_handoff
        text = make_handoff.render(self.INFO)
        order = text.split("## 3. 执行顺序")[1].split("## 4.")[0]
        for task in w.TASKS:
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
        self.assertEqual(check_package.check_zip(path), [])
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
        self.assertIn("not_enough_samples_per_generation_state", w.score_w6(one_sided)["reasons"])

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
        lines = [json.dumps({"ts": "2026-12-03T00:00:10+00:00", "origin": "x",
                             "msg": {"type": "send_result", "ok": True}}),
                 "not json",
                 json.dumps({"ts": "2026-12-03T00:00:30+00:00", "type": "reply_complete"}),
                 json.dumps({"ts": "2026-12-03T00:01:10+00:00", "type": "send_result", "ok": True}),
                 json.dumps({"ts": "2026-12-03T00:01:00+00:00", "type": "send_result", "ok": False})]
        events = w.parse_outbox_events(lines)
        self.assertEqual([k for _t, k in events], ["sent", "complete", "sent"])
        mk = lambda t: {"t": t, "truth": {"completed": None}}
        out = w.annotate_completed([mk("2026-12-03T00:00:05+00:00"), mk("2026-12-03T00:00:20+00:00"),
                                    mk("2026-12-03T00:00:40+00:00"), mk("2026-12-03T00:01:20+00:00")], events)
        self.assertEqual([s["truth"]["completed"] for s in out], [None, False, True, False])
