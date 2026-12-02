"""Redaction and leak scanner. Simulated data only."""
import os
import tempfile
import unittest

from devtools_evidence import EvidenceWriteError, write_evidence
from devtools_redact import fingerprint, find_leaks, origin_class, redact_text

EXT = "jeelmedmciafjnfdpnjgbgipplcddhka"


class RedactTests(unittest.TestCase):
    def test_origin_classes(self):
        cases = {
            "https://chatgpt.com/c/abc?x=1": "chatgpt",
            "https://sub.chatgpt.com/": "chatgpt",
            "https://muse.ai/x": "muse",
            "chrome-extension://" + EXT + "/background.js": "extension_own",
            "chrome-extension://" + "a" * 32 + "/x.js": "extension_other",
            "about:blank": "browser_internal",
            "data:text/html,<p>": "browser_internal",
            "http://127.0.0.1:18765/x": "local_fixture",
            "https://chatgpt.com.evil.example/": "other",
            "not a url": "other",
        }
        for url, expected in cases.items():
            self.assertEqual(origin_class(url, EXT), expected, url)

    def test_redact_text_removes_sensitive_material(self):
        raw = ("GET https://chatgpt.com/backend-api/c/PRIVATE?token=abc123 for "
               "alice@example.com Authorization: Bearer abcdefghijklmnop "
               "cookie=sessionvalue " + "A" * 40)
        clean = redact_text(raw, limit=200)
        for secret in ("PRIVATE", "abc123", "alice@example.com", "abcdefghijklmnop",
                       "sessionvalue", "A" * 40):
            self.assertNotIn(secret, clean)
        self.assertEqual(find_leaks({"v": clean}), [])

    def test_find_leaks_flags_each_kind(self):
        kinds = {
            "https://chatgpt.com/c/1": "url",
            "bob@example.com": "email",
            "Bearer abcdefghijklmnop": "credential",
            "token=xyz": "credential",
            "Z" * 40: "token",
            "x" * 200: "string_too_long",
        }
        for value, kind in kinds.items():
            found = [k for _, k in find_leaks({"v": value})]
            self.assertIn(kind, found, value[:20])

    def test_find_leaks_never_echoes_value(self):
        leaks = find_leaks({"v": "https://chatgpt.com/c/SECRETID"})
        self.assertNotIn("SECRETID", repr(leaks))

    def test_unsupported_types_and_bad_keys_flagged(self):
        self.assertTrue(find_leaks({"v": object()}))
        self.assertTrue(find_leaks({1: "x"}))

    def test_fingerprint_is_stable_short_and_not_reversible_text(self):
        self.assertEqual(fingerprint("boom"), fingerprint("boom"))
        self.assertNotEqual(fingerprint("boom"), fingerprint("bang"))
        self.assertEqual(len(fingerprint("boom")), 12)

    def test_safe_report_has_no_leaks(self):
        report = {"status": "pass", "counts": {"chatgpt": 1}, "flag": True, "n": 3,
                  "fp": fingerprint("x")}
        self.assertEqual(find_leaks(report), [])


class EvidenceWriterTests(unittest.TestCase):
    base = {"schema": "s", "scope": "observe_only", "authority": "none",
            "environment": "simulated", "checks": {"a": {"status": "pass"}}}

    def test_writes_once_never_overwrites(self):
        with tempfile.TemporaryDirectory() as d:
            from datetime import datetime, timezone
            now = datetime(2026, 12, 3, tzinfo=timezone.utc)
            path = write_evidence(self.base, d, now=now)
            self.assertTrue(os.path.isfile(path))
            with self.assertRaises(EvidenceWriteError) as ctx:
                write_evidence(self.base, d, now=now)
            self.assertEqual(str(ctx.exception), "file_exists")

    def test_refuses_leaky_or_authoritative_or_missing_dir(self):
        with tempfile.TemporaryDirectory() as d:
            leaky = dict(self.base, checks={"u": "https://chatgpt.com/c/1"})
            with self.assertRaises(EvidenceWriteError):
                write_evidence(leaky, d)
            with self.assertRaises(EvidenceWriteError):
                write_evidence(dict(self.base, authority="approve"), d)
            self.assertEqual(os.listdir(d), [])
        with self.assertRaises(EvidenceWriteError):
            write_evidence(self.base, os.path.join(d, "nope"))


if __name__ == "__main__":
    unittest.main()
