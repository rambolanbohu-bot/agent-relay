"""poc_record logic and its link to executors/policy. Simulated: no Kiro was run."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import poc_record as pr  # noqa: E402
import policy  # noqa: E402


class PocRecordTests(unittest.TestCase):
    def full(self, **fail):
        data = pr.load("/nonexistent")
        for name in pr.CHECKS:
            pr.set_check(data, name, "fail" if name in fail else "pass", "observed on disposable repo")
        return data

    def test_nothing_is_passed_by_default(self):
        data = pr.load("/nonexistent")
        self.assertEqual(pr.missing(data), list(pr.CHECKS))
        with self.assertRaises(ValueError):
            pr.finalize(data)

    def test_one_failed_or_missing_check_blocks_finalisation(self):
        with self.assertRaises(ValueError) as ctx:
            pr.finalize(self.full(comment_trigger=True))
        self.assertIn("failed_checks:comment_trigger", str(ctx.exception))
        data = self.full()
        del data["checks"]["credit_usage_recorded"]
        with self.assertRaises(ValueError) as ctx:
            pr.finalize(data)
        self.assertIn("unrecorded_checks:credit_usage_recorded", str(ctx.exception))

    def test_finalised_evidence_verifies_under_policy_and_nothing_else_does(self):
        raw, sha = pr.finalize(self.full())
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "poc.json"), "wb") as handle:
                handle.write(raw)
            entry = {"poc_evidence": "poc.json", "poc_evidence_sha256": sha}
            self.assertEqual(policy.poc_verified(entry, root, "kiro_web_github"), (True, "verified"))
            entry["poc_evidence_sha256"] = "0" * 64
            self.assertFalse(policy.poc_verified(entry, root, "kiro_web_github")[0])

    def test_invalid_input_rejected(self):
        data = pr.load("/nonexistent")
        for args in (("nope", "pass", "x"), ("label_trigger", "maybe", "x"),
                     ("label_trigger", "pass", ""), ("label_trigger", "pass", "token: abc123"),
                     ("label_trigger", "pass", "x" * 200)):
            with self.assertRaises(ValueError, msg=str(args)):
                pr.set_check(data, *args)

    def test_cli_round_trip_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as root:
            draft = os.path.join(root, "d.json")
            for name in pr.CHECKS:
                self.assertEqual(pr.main(["--file", draft, "set", name, "pass", "seen"]), 0)
            out = os.path.join(root, "out.json")
            self.assertEqual(pr.main(["--file", draft, "finalize", "--out", out]), 0)
            self.assertEqual(pr.main(["--file", draft, "finalize", "--out", out]), 1)


if __name__ == "__main__":
    unittest.main()
