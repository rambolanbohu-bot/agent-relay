"""build_dist.py: clean release directory from a Git tree (core test)."""
import hashlib
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import build_dist  # noqa: E402
import check_package  # noqa: E402

IN_GIT = os.path.exists(os.path.join(PKG, ".git"))
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")


def git(repo, *args):
    subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, env=GIT_ENV)


class SyntheticRepoTests(unittest.TestCase):
    def make_repo(self, tmp):
        git(tmp, "init", "-q")
        files = {
            "SKILL.md": b"s", "install.py": b"i\r\n", "LICENSE": b"l",
            "docs/a.md": b"a", "tests/t.py": b"t", "orchestrator/run.py": b"r",
            "experimental/x.py": b"dev", ".github/workflows/ci.yml": b"ci",
            "cws-review/z.zip": b"zip", "MANIFEST.json": b"{}", "other/o.txt": b"o",
            ".gitignore": b"x", "notes.md": b"root file not on the list",
        }
        for rel, data in files.items():
            path = os.path.join(tmp, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as handle:
                handle.write(data)
        git(tmp, "add", "-A")
        git(tmp, "commit", "-qm", "x")
        with open(os.path.join(tmp, "docs", "untracked.md"), "w") as handle:
            handle.write("never committed")

    def test_allow_list_only_and_tracked_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.make_repo(tmp)
            paths = [p for p, _ in build_dist.release_paths(tmp, "HEAD")]
            self.assertEqual(paths, ["LICENSE", "SKILL.md", "docs/a.md", "install.py",
                                     "orchestrator/run.py", "tests/t.py"])

    def test_missing_required_file_is_an_error_not_skipped(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as out:
            self.make_repo(tmp)
            with self.assertRaises(build_dist.DistError) as ctx:
                build_dist.build(tmp, "HEAD", os.path.join(out, "d"))
            self.assertIn("required files missing", str(ctx.exception))
            self.assertIn("transport/agent-relay-host.exe", str(ctx.exception))


@unittest.skipUnless(IN_GIT, "needs the Git source repository")
class RealTreeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = os.path.join(cls.tmp.name, "dist")
        cls.manifest = build_dist.build(PKG, "HEAD", cls.out)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def walk(self):
        rels = []
        for dirpath, _dirs, names in os.walk(self.out):
            for name in names:
                rels.append(os.path.relpath(os.path.join(dirpath, name), self.out).replace(os.sep, "/"))
        return rels

    def test_clean_of_source_control_and_dev_content(self):
        rels = self.walk()
        self.assertEqual(check_package.hygiene_errors(rels, "dist"), [])
        for banned in (".git", "experimental", ".github", "cws-review", "distribution"):
            self.assertFalse([r for r in rels if r.split("/")[0] == banned], banned)

    def test_every_file_is_allow_listed(self):
        for rel in self.walk():
            top = rel.split("/")[0]
            self.assertTrue(rel in build_dist.RELEASE_ROOT_FILES or rel == "MANIFEST.json"
                            or top in build_dist.RELEASE_DIRS, rel)

    def test_manifest_describes_the_built_content_and_passes_checks(self):
        self.assertEqual(check_package.check_dir(self.out), [])
        listed = set(self.manifest["files"])
        actual = {r for r in self.walk() if r != "MANIFEST.json" and "__pycache__" not in r}
        self.assertEqual(listed, actual)
        self.assertEqual(self.manifest["file_count"], len(actual))

    def test_files_are_raw_git_blobs(self):
        for rel in ("transport/agent-relay-host.exe", "install.bat", "orchestrator/run.py"):
            blob = subprocess.run(["git", "-C", PKG, "show", "HEAD:" + rel],
                                  capture_output=True, check=True).stdout
            with open(os.path.join(self.out, *rel.split("/")), "rb") as handle:
                self.assertEqual(hashlib.sha256(handle.read()).hexdigest(),
                                 hashlib.sha256(blob).hexdigest(), rel)

    def test_build_is_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            again = build_dist.build(PKG, "HEAD", os.path.join(tmp, "d"))
        self.assertEqual(again, self.manifest)

    def test_zip_is_deterministic_and_passes_the_package_check(self):
        import zipfile
        with tempfile.TemporaryDirectory() as tmp:
            first, second = os.path.join(tmp, "a.zip"), os.path.join(tmp, "b.zip")
            build_dist.write_zip(self.out, first)
            build_dist.write_zip(self.out, second)
            with open(first, "rb") as a, open(second, "rb") as b:
                self.assertEqual(hashlib.sha256(a.read()).hexdigest(), hashlib.sha256(b.read()).hexdigest())
            with zipfile.ZipFile(first) as zf:
                names = zf.namelist()
                self.assertIn("MANIFEST.json", names)
                self.assertEqual(names, sorted(names))
                self.assertFalse([n for n in names if "__pycache__" in n or n.endswith(".pyc")
                                  or "test-output-" in n])
            self.assertEqual(check_package.check_zip(first), [])
            with self.assertRaises(build_dist.DistError):
                build_dist.write_zip(self.out, first)

    def test_non_empty_output_directory_is_refused(self):
        with self.assertRaises(build_dist.DistError):
            build_dist.build(PKG, "HEAD", self.out)

    def test_executors_and_dispatch_ship_but_experimental_does_not(self):
        rels = set(self.walk())
        self.assertIn("executors/executor_base.py", rels)
        self.assertIn("orchestrator/executor_dispatch.py", rels)
        self.assertFalse([r for r in rels if r.startswith("experimental/")])


if __name__ == "__main__":
    unittest.main()
