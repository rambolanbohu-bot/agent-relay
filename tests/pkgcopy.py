"""Copy the package for tests that simulate an installed or delivered package.

A Git checkout also holds .git (read-only pack files that cannot be removed on
Windows), CI files, experimental code and build output. None of that is part
of a package, and an installer/uninstaller test must not copy it.
"""
import os
import shutil

SKIP_TOP_LEVEL = frozenset((".git", ".github", ".kiro", "build", "experimental",
                            "cws-review", "distribution", "node_modules"))


def _ignore(directory, names):
    skipped = {"__pycache__"}
    if os.path.abspath(directory) == _ignore.root:
        skipped |= SKIP_TOP_LEVEL & set(names)
    return skipped | {n for n in names if n.endswith(".pyc")}


def copy_package(src, dst):
    _ignore.root = os.path.abspath(src)
    return shutil.copytree(src, dst, ignore=_ignore)
