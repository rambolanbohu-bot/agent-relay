"""Build the Codex task books.

    candidate 1 (historical, frozen):  HANDOFF-HEADER.md.tmpl + TASKBOOK-1.md -> CODEX-HANDOFF.md
                                       from candidate/rc15/BUILD-INFO.json
    candidate 2 (current):             HANDOFF-HEADER-2.md.tmpl + TASKBOOK.md -> CODEX-HANDOFF-2.md
                                       from candidate/rc15/BUILD-INFO-2.json

    python make_handoff.py [--candidate 1|2]           # default 1
    python make_handoff.py --candidate 2 --check       # exit 1 if out of date

TASKBOOK-1.md is the task book Codex used for candidate 1 (commit d53bda3);
CODEX-HANDOFF.md regenerated from it is byte-identical to that commit's file.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
CANDIDATES = {
    "1": {"info": os.path.join(REPO, "candidate", "rc15", "BUILD-INFO.json"),
          "header": "HANDOFF-HEADER.md.tmpl", "taskbook": "TASKBOOK-1.md", "out": "CODEX-HANDOFF.md"},
    "2": {"info": os.path.join(REPO, "candidate", "rc15", "BUILD-INFO-2.json"),
          "header": "HANDOFF-HEADER-2.md.tmpl", "taskbook": "TASKBOOK.md", "out": "CODEX-HANDOFF-2.md"},
}
BUILD_INFO = CANDIDATES["1"]["info"]
OUT = os.path.join(HERE, CANDIDATES["1"]["out"])
KEYS = ("FREEZE_COMMIT", "SOURCE_COMMIT", "ZIP_NAME", "ZIP_SHA256")


def read(path):
    with open(path, "r", encoding="utf-8", newline="") as handle:
        return handle.read().replace("\r\n", "\n")


def render(info, candidate="1"):
    spec = CANDIDATES[candidate]
    text = read(os.path.join(HERE, spec["header"]))
    for key in KEYS:
        text = text.replace("{%s}" % key, str(info[key]))
    if "{" in text and any("{%s}" % k in text for k in KEYS):
        raise ValueError("unreplaced placeholder")
    return text + read(os.path.join(HERE, spec["taskbook"]))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--candidate", choices=sorted(CANDIDATES), default="1")
    args = parser.parse_args(argv)
    spec = CANDIDATES[args.candidate]
    out = os.path.join(HERE, spec["out"])
    with open(spec["info"], "r", encoding="utf-8") as handle:
        info = json.load(handle)
    text = render({"FREEZE_COMMIT": info["freeze_commit"], "SOURCE_COMMIT": info["source_commit"],
                   "ZIP_NAME": info["zip_name"], "ZIP_SHA256": info["zip_sha256"]}, args.candidate)
    if args.check:
        return 0 if os.path.exists(out) and read(out) == text else 1
    with open(out, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    print("wrote", os.path.relpath(out, REPO))
    return 0


if __name__ == "__main__":
    sys.exit(main())
