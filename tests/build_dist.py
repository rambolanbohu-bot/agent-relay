#!/usr/bin/env python3
"""Build a clean release directory from a Git tree (RC15).

Three environments are kept apart on purpose:
  1. Git source repository: development tree, contains .git, experimental
     code, review artifacts and CI files. It is never itself a release.
  2. Release directory (this tool's output): ONLY the files named by
     RELEASE_ROOT_FILES / RELEASE_DIRS, read as raw blobs from a Git tree
     (no working-tree edits, no untracked or ignored files, no line-ending
     conversion). Its MANIFEST.json is generated from what is actually in
     it, then verified by tests/check_package.py.
  3. Windows real install and run: out of scope for this tool; see
     experimental/WINDOWS-ACCEPTANCE-TASKS.md.

This is an ALLOW-list. Nothing is made to pass by widening an exclusion:
a file ships only if its path is listed here, a required file that is
missing from the tree is an error, and check_package rejects any
source-control or development-only entry found in a release directory.

The output is a NEW candidate. It is not byte-identical to the frozen
RC14 v6 ZIP (SHA-256 81f3505b...); that ZIP is not in this repository.

Usage:
    python tests/build_dist.py --out build/dist [--tree HEAD] [--verify]
"""
import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import check_package  # noqa: E402

RELEASE_ROOT_FILES = ("SKILL.md", "README.md", "LICENSE", "install.bat", "install.py",
                      "uninstall.bat", "uninstall.py")
RELEASE_DIRS = ("approvals", "docs", "executors", "orchestrator", "protocol", "tests",
                "transport", "windows_e2e_test")


class DistError(Exception):
    pass


def _git(repo, *args):
    done = subprocess.run(["git", "-C", repo, *args], capture_output=True)
    if done.returncode != 0:
        raise DistError("git %s failed: %s" % (args[0], done.stderr.decode("utf-8", "replace").strip()))
    return done.stdout


def release_paths(repo, tree):
    """(path, blob_sha) for every tracked file the release allows."""
    out = _git(repo, "ls-tree", "-r", "-z", "--full-tree", tree)
    entries = []
    for item in out.split(b"\0"):
        if not item:
            continue
        meta, path = item.split(b"\t", 1)
        mode, kind, sha = meta.decode().split()
        path = path.decode("utf-8")
        if kind != "blob" or mode == "120000":  # no symlinks, no submodules
            continue
        top = path.split("/", 1)[0]
        if path in RELEASE_ROOT_FILES or (("/" in path) and top in RELEASE_DIRS):
            entries.append((path, sha))
    return sorted(entries)


def build(repo, tree, out_dir):
    """Write the release directory. Returns the manifest dict."""
    if os.path.exists(out_dir) and os.listdir(out_dir):
        raise DistError("output directory is not empty: " + out_dir)
    entries = release_paths(repo, tree)
    present = {p for p, _ in entries}
    missing = [r for r in check_package.REQUIRED_FILES
               if r != check_package.MANIFEST_REL and r not in present]
    if missing:
        raise DistError("required files missing from tree %s: %s" % (tree, ", ".join(missing)))
    for path, sha in entries:
        target = os.path.join(out_dir, *path.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as handle:
            handle.write(_git(repo, "cat-file", "blob", sha))
    manifest = check_package.write_manifest(out_dir)
    errors = check_package.check_dir(out_dir)
    if errors:
        raise DistError("built directory failed check_package:\n  " + "\n  ".join(errors))
    return manifest


def verify(out_dir):
    """Run the core suite from inside the release directory itself."""
    done = subprocess.run([sys.executable, os.path.join("tests", "run_tests.py"), "--suite", "core"],
                          cwd=out_dir)
    return done.returncode


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", required=True)
    parser.add_argument("--tree", default="HEAD")
    parser.add_argument("--repo", default=PKG)
    parser.add_argument("--verify", action="store_true",
                        help="run the core test suite inside the built directory")
    args = parser.parse_args(argv)
    try:
        manifest = build(args.repo, args.tree, args.out)
    except DistError as error:
        print("DIST BUILD FAILED:", error)
        return 1
    print("DIST BUILT: %d files, %d bytes, manifest generated from the built content"
          % (manifest["file_count"], manifest["total_bytes"]))
    if args.verify:
        return verify(args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
