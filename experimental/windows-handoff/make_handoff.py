"""Build CODEX-HANDOFF.md = HANDOFF-HEADER.md.tmpl (identity, order, isolation) + TASKBOOK.md.

    python make_handoff.py                # uses candidate/rc15/BUILD-INFO.json
    python make_handoff.py --check        # exit 1 if CODEX-HANDOFF.md is out of date
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
BUILD_INFO = os.path.join(REPO, "candidate", "rc15", "BUILD-INFO.json")
OUT = os.path.join(HERE, "CODEX-HANDOFF.md")
KEYS = ("FREEZE_COMMIT", "SOURCE_COMMIT", "ZIP_NAME", "ZIP_SHA256")


def read(path):
    with open(path, "r", encoding="utf-8", newline="") as handle:
        return handle.read().replace("\r\n", "\n")


def render(info):
    text = read(os.path.join(HERE, "HANDOFF-HEADER.md.tmpl"))
    for key in KEYS:
        text = text.replace("{%s}" % key, str(info[key]))
    if "{" in text and any("{%s}" % k in text for k in KEYS):
        raise ValueError("unreplaced placeholder")
    return text + read(os.path.join(HERE, "TASKBOOK.md"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    with open(BUILD_INFO, "r", encoding="utf-8") as handle:
        info = json.load(handle)
    text = render({"FREEZE_COMMIT": info["freeze_commit"], "SOURCE_COMMIT": info["source_commit"],
                   "ZIP_NAME": info["zip_name"], "ZIP_SHA256": info["zip_sha256"]})
    if args.check:
        return 0 if os.path.exists(OUT) and read(OUT) == text else 1
    with open(OUT, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    print("wrote", os.path.relpath(OUT, REPO))
    return 0


if __name__ == "__main__":
    sys.exit(main())
