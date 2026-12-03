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
        self.assertEqual(len(w.TASKS), 13)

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
