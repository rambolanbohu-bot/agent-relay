"""P0-01: Windows-safe state files (storage.py).

S01 a target held by another handle (PermissionError / WinError 5) is retried, then saved
S02 a permanent failure raises StorageError, keeps the previous file and leaves no temp file
S03 16 threads saving the same file never share a temp file and never fail
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from relay_app import storage  # noqa: E402


class WinError5(PermissionError):
    winerror = 5


class Tests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "M-1.json")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_s01_retry(self):
        real, n = os.replace, {"left": 3}

        def flaky(a, b):
            if n["left"]:
                n["left"] -= 1
                raise WinError5(5, "Access is denied")
            return real(a, b)
        with mock.patch("os.replace", flaky), mock.patch("time.sleep"):
            storage.write_json(self.path, {"v": 1})
        self.assertEqual(storage.read_json(self.path), {"v": 1})
        self.assertEqual(os.listdir(self.dir), ["M-1.json"])

    def test_s02_permanent(self):
        storage.write_json(self.path, {"v": "old"})
        with mock.patch("os.replace", side_effect=WinError5(5, "Access is denied")), mock.patch("time.sleep"):
            with self.assertRaises(storage.StorageError):
                storage.write_json(self.path, {"v": "new"})
        self.assertEqual(storage.read_json(self.path), {"v": "old"})
        self.assertEqual(os.listdir(self.dir), ["M-1.json"])

    def test_s03_threads(self):
        errors = []

        def run(i):
            try:
                for k in range(20):
                    storage.write_json(self.path, {"t": i, "k": k})
            except Exception as e:
                errors.append(e)
        ts = [threading.Thread(target=run, args=(i,)) for i in range(16)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errors, [])
        self.assertIn("t", storage.read_json(self.path))
        self.assertEqual(os.listdir(self.dir), ["M-1.json"])


if __name__ == "__main__":
    unittest.main()
