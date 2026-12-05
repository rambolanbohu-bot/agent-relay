"""Build the Codex task books.

    candidate 1 (historical, frozen):  HANDOFF-HEADER.md.tmpl + TASKBOOK-1.md -> CODEX-HANDOFF.md
                                       from candidate/rc15/BUILD-INFO.json
    candidate 2 (historical, frozen):  HANDOFF-HEADER-2.md.tmpl + TASKBOOK-2.md -> CODEX-HANDOFF-2.md
                                       from candidate/rc15/BUILD-INFO-2.json
    candidate 3 (historical, frozen):  HANDOFF-HEADER-3.md.tmpl + TASKBOOK-3.md -> CODEX-HANDOFF-3.md
                                       from candidate/rc15/BUILD-INFO-3.json
    candidate 4 (historical, frozen):  HANDOFF-HEADER-4.md.tmpl + TASKBOOK-4.md -> CODEX-HANDOFF-4.md
                                       from candidate/rc15/BUILD-INFO-4.json
    candidate 5 (historical, frozen):  HANDOFF-HEADER-5.md.tmpl + TASKBOOK-5.md -> CODEX-HANDOFF-5.md
                                       from candidate/rc15/BUILD-INFO-5.json
    candidate 6 (historical, frozen):  HANDOFF-HEADER-6.md.tmpl + TASKBOOK-6.md -> CODEX-HANDOFF-6.md
                                       from candidate/rc15/BUILD-INFO-6.json
    candidate 7 (historical, frozen):  HANDOFF-HEADER-7.md.tmpl + TASKBOOK-7.md -> CODEX-HANDOFF-7.md
                                       from candidate/rc15/BUILD-INFO-7.json
    candidate 8 (current):             HANDOFF-HEADER-8.md.tmpl + TASKBOOK.md -> CODEX-HANDOFF-8.md
                                       from candidate/rc15/BUILD-INFO-8.json

    python make_handoff.py [--candidate 1|2|3|4|5|6|7|8] # default 1
    python make_handoff.py --candidate 8 --check       # exit 1 if out of date

TASKBOOK-1.md is the task book Codex used for candidate 1 (commit d53bda3); TASKBOOK-2.md the one for
candidate 2 (commit 52b1e35), TASKBOOK-3.md the one for candidate 3 (commit f0d924b), TASKBOOK-4.md the one for candidate 4 (commit f8c8651), TASKBOOK-5.md the one for candidate 5 (commit 84091dc), TASKBOOK-6.md the one for candidate 6 (commit ce4ac40), TASKBOOK-7.md the one for candidate 7 (commit 11d182d). The handoffs regenerated from them are byte-identical to those commits'.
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
          "header": "HANDOFF-HEADER-2.md.tmpl", "taskbook": "TASKBOOK-2.md", "out": "CODEX-HANDOFF-2.md"},
    "3": {"info": os.path.join(REPO, "candidate", "rc15", "BUILD-INFO-3.json"),
          "header": "HANDOFF-HEADER-3.md.tmpl", "taskbook": "TASKBOOK-3.md", "out": "CODEX-HANDOFF-3.md"},
    "4": {"info": os.path.join(REPO, "candidate", "rc15", "BUILD-INFO-4.json"),
          "header": "HANDOFF-HEADER-4.md.tmpl", "taskbook": "TASKBOOK-4.md", "out": "CODEX-HANDOFF-4.md"},
    "5": {"info": os.path.join(REPO, "candidate", "rc15", "BUILD-INFO-5.json"),
          "header": "HANDOFF-HEADER-5.md.tmpl", "taskbook": "TASKBOOK-5.md", "out": "CODEX-HANDOFF-5.md"},
    "6": {"info": os.path.join(REPO, "candidate", "rc15", "BUILD-INFO-6.json"),
          "header": "HANDOFF-HEADER-6.md.tmpl", "taskbook": "TASKBOOK-6.md", "out": "CODEX-HANDOFF-6.md"},
    "7": {"info": os.path.join(REPO, "candidate", "rc15", "BUILD-INFO-7.json"),
          "header": "HANDOFF-HEADER-7.md.tmpl", "taskbook": "TASKBOOK-7.md", "out": "CODEX-HANDOFF-7.md"},
    "8": {"info": os.path.join(REPO, "candidate", "rc15", "BUILD-INFO-8.json"),
          "header": "HANDOFF-HEADER-8.md.tmpl", "taskbook": "TASKBOOK.md", "out": "CODEX-HANDOFF-8.md"},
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
