"""LIMITED connectivity PoC against the disposable repo ONLY. Not formal acceptance.

Scope (owner-authorised): in rambolanbohu-bot/agent-relay-kiro-poc, create test issues, apply
the `kiro` label, post `/kiro`, observe issues/PRs/branches. Nothing else is expressible:
no merge, close, delete, branch write, contents write, settings, or any other repository.

This tool deliberately does NOT go through the Human Approval Gate and does NOT use the
Executor Adapter's submit path, so it can never be cited as adapter or approval evidence.
It also does not touch the formal safety checks (executors/*): the repository's missing
branch protection is reported as BLOCKED here, not waived there.

    python poc_connectivity.py baseline                     # record main SHAs before anything
    python poc_connectivity.py preflight
    python poc_connectivity.py open --task POC-API-LABEL --how label|manual|comment
    python poc_connectivity.py add-label --issue N          # API label on an existing issue
    python poc_connectivity.py comment --issue N            # API `/kiro` comment
    python poc_connectivity.py observe --issue N            # read-only, one shot
    python poc_connectivity.py final-check                  # main SHAs unchanged?
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "executors"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "orchestrator"))
from executor_base import TaskSpec  # noqa: E402
from kiro_github import MARKER_FMT, GitHubApi, safe_name  # noqa: E402

POC_REPO = "rambolanbohu-bot/agent-relay-kiro-poc"
OFFICIAL_REPO = "rambolanbohu-bot/agent-relay"
R = re.escape(POC_REPO)
# Allowlist: method, path regex. Only the PoC repository; only these verbs.
ALLOWED = (
    ("GET", re.compile(r"^repos/%s$" % R)),
    ("GET", re.compile(r"^repos/%s/(branches|commits)/[^/]+$" % R)),
    ("GET", re.compile(r"^repos/%s/(branches|issues|pulls|labels)(\?.*)?$" % R)),
    ("GET", re.compile(r"^repos/%s/issues/\d+(/comments|/events|/timeline)?(\?.*)?$" % R)),
    ("GET", re.compile(r"^repos/%s/pulls/\d+(/files|/commits)?(\?.*)?$" % R)),
    ("GET", re.compile(r"^repos/%s/commits/[0-9a-f]{7,40}/check-runs(\?.*)?$" % R)),
    ("GET", re.compile(r"^repos/%s$" % re.escape(OFFICIAL_REPO))),
    ("GET", re.compile(r"^repos/%s/branches/main$" % re.escape(OFFICIAL_REPO))),
    ("POST", re.compile(r"^repos/%s/issues$" % R)),
    ("POST", re.compile(r"^repos/%s/issues/\d+/labels$" % R)),
    ("POST", re.compile(r"^repos/%s/issues/\d+/comments$" % R)),
)
COMMENT_TEXTS = ("/kiro", "/kiro please start this task")  # fixed strings only; nothing free-form
STATE_FILE = os.path.join(HERE, "results", "connectivity-state.json")


class PocError(Exception):
    pass


def make_api(runner=None):
    """GitHubApi with this tool's much narrower allowlist swapped in."""
    api = GitHubApi(runner) if runner else GitHubApi()
    original = api.request

    def request(method, path, body=None):
        if not any(m == method and rx.match(path) for m, rx in ALLOWED):
            raise PocError("request_not_allowed: %s %s" % (method, path.split("?")[0]))
        import kiro_github
        saved = kiro_github.ALLOWED_REQUESTS
        kiro_github.ALLOWED_REQUESTS = ALLOWED  # same client, narrower rules, restored right after
        try:
            return original(method, path, body)
        finally:
            kiro_github.ALLOWED_REQUESTS = saved
    api.request = request
    return api


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {"log": []}


def save_state(state):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(state, handle, indent=2, sort_keys=True)


def record(_state, _event, **fields):
    _state["log"].append(dict(t=now(), event=_event, **fields))


def main_shas(api):
    return {"official_main": api.request("GET", "repos/%s/branches/main" % OFFICIAL_REPO)["commit"]["sha"],
            "poc_main": api.request("GET", "repos/%s/branches/main" % POC_REPO)["commit"]["sha"]}


def connectivity_preflight(api):
    """Connectivity-only checks. Branch protection is reported BLOCKED (free plan cannot
    protect private-repo branches); it is NOT waived for formal acceptance."""
    info = api.request("GET", "repos/%s" % POC_REPO)
    issues = api.request("GET", "repos/%s/issues?state=all&per_page=100" % POC_REPO)
    checks = {"is_the_disposable_repo": info.get("full_name") == POC_REPO,
              "private": info.get("private") is True, "not_a_fork": not info.get("fork"),
              "not_archived": not info.get("archived"), "issues_enabled": info.get("has_issues", True) is True,
              "we_can_write": bool((info.get("permissions") or {}).get("push")),
              "default_branch_is_main": info.get("default_branch") == "main"}
    open_now = [i for i in issues if isinstance(i, dict) and i.get("state") == "open"] if isinstance(issues, list) else None
    checks["no_other_open_poc_issue"] = open_now == [] if open_now is not None else False
    return {"ok": all(checks.values()), "checks": checks,
            "blocked_not_waived": {"default_branch_protection": "BLOCKED: free plan, no protection on private repos"}}


def spec_for(task):
    with open(os.path.join(HERE, "hello-kiro.spec.md"), "r", encoding="utf-8") as handle:
        text = handle.read()
    return TaskSpec(task, POC_REPO, "Add HELLO-KIRO.md", text)


def cmd_open(api, state, task, how):
    spec = spec_for(task)
    body = MARKER_FMT % (spec.task_id, spec.spec_sha256) + "\n\n" + spec.spec_text
    payload = {"title": "[agent-relay] " + spec.title, "body": body}
    if how == "label":
        payload["labels"] = ["kiro"]
    issue = api.request("POST", "repos/%s/issues" % POC_REPO, payload)
    record(state, "issue_opened", task=task, how=how, issue=issue["number"], with_label=(how == "label"))
    if how == "comment":
        api.request("POST", "repos/%s/issues/%d/comments" % (POC_REPO, issue["number"]), {"body": "/kiro"})
        record(state, "api_comment_posted", issue=issue["number"])
    return {"issue": issue["number"], "how": how}


LOGIN_RE = re.compile(r"^[A-Za-z0-9-]{1,39}(\[bot\])?$")
SESSION_RE = re.compile(r"https://app\.kiro\.dev/session/([0-9a-fA-F-]{36})")


def login(value):
    """GitHub login alphabet only (``[bot]`` suffix allowed); anything else is hashed."""
    return value if isinstance(value, str) and LOGIN_RE.match(value) else safe_name(value)


def observe(api, issue):
    """One read-only pass. External text is never copied: only authors, ids, lengths, hashes,
    sanitised names, and counts."""
    info = api.request("GET", "repos/%s/issues/%d" % (POC_REPO, issue))
    comments = api.request("GET", "repos/%s/issues/%d/comments?per_page=100" % (POC_REPO, issue))
    events = api.request("GET", "repos/%s/issues/%d/events?per_page=100" % (POC_REPO, issue))
    pulls = api.request("GET", "repos/%s/pulls?state=all&per_page=100" % POC_REPO)
    branches = api.request("GET", "repos/%s/branches?per_page=100" % POC_REPO)
    def who(item):
        return login((item.get("user") or item.get("actor") or {}).get("login", ""))
    sessions = sorted({m.group(1).lower() for c in comments for m in [SESSION_RE.search(c.get("body") or "")]
                       if m and (c.get("user") or {}).get("login") == "kiro-agent[bot]"})
    return {
        "issue": issue, "state": info.get("state"), "labels": [safe_name(l.get("name")) for l in info.get("labels", [])],
        "comments": [{"author": who(c), "author_type": (c.get("user") or {}).get("type"),
                      "len": len(c.get("body") or ""),
                      "sha8": hashlib.sha256((c.get("body") or "").encode("utf-8")).hexdigest()[:8],
                      "mentions_kiro_command": "/kiro" in (c.get("body") or "")} for c in comments],
        "events": [{"event": e.get("event"), "actor": who(e),
                    "actor_type": (e.get("actor") or {}).get("type")} for e in events],
        "pull_requests": [{"number": p["number"], "state": p["state"], "head": safe_name((p.get("head") or {}).get("ref")),
                           "author": who(p), "mentions_issue": bool(re.search(r"(?<![\w/])#%d(?!\w)" % issue,
                                                                              (p.get("title") or "") + (p.get("body") or "")))}
                          for p in pulls],
        "branches": [safe_name(b.get("name")) for b in branches],
        "kiro_session_ids": sessions, "untrusted_external_data": True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("baseline")
    sub.add_parser("preflight")
    sub.add_parser("final-check")
    p = sub.add_parser("open")
    p.add_argument("--task", required=True)
    p.add_argument("--how", required=True, choices=("label", "manual", "comment"))
    for name in ("add-label", "comment", "observe"):
        p = sub.add_parser(name)
        p.add_argument("--issue", type=int, required=True)
        if name == "comment":
            p.add_argument("--text", default="/kiro", choices=sorted(COMMENT_TEXTS))
    args = parser.parse_args(argv)
    api, state = make_api(), load_state()
    try:
        if args.cmd == "baseline":
            state["baseline"] = dict(main_shas(api), at=now())
            record(state, "baseline", **state["baseline"])
            out = state["baseline"]
        elif args.cmd == "preflight":
            out = connectivity_preflight(api)
            record(state, "preflight", ok=out["ok"])
        elif args.cmd == "open":
            if "baseline" not in state:
                raise PocError("run baseline first")
            out = cmd_open(api, state, args.task, args.how)
        elif args.cmd == "add-label":
            api.request("POST", "repos/%s/issues/%d/labels" % (POC_REPO, args.issue), {"labels": ["kiro"]})
            record(state, "api_label_added", issue=args.issue)
            out = {"issue": args.issue, "label_added": True}
        elif args.cmd == "comment":
            api.request("POST", "repos/%s/issues/%d/comments" % (POC_REPO, args.issue), {"body": args.text})
            record(state, "api_comment_posted", issue=args.issue, text=args.text)
            out = {"issue": args.issue, "comment_posted": True}
        elif args.cmd == "observe":
            out = observe(api, args.issue)
            record(state, "observed", issue=args.issue, state=out["state"], prs=len(out["pull_requests"]),
                   comments=len(out["comments"]), events=len(out["events"]))
        else:
            after = main_shas(api)
            before = state.get("baseline", {})
            out = {"before": before, "after": after,
                   "official_main_unchanged": before.get("official_main") == after["official_main"],
                   "poc_main_unchanged": before.get("poc_main") == after["poc_main"]}
            record(state, "final_check", **{k: v for k, v in out.items() if k.endswith("unchanged")})
    except PocError as error:
        print(json.dumps({"refused": str(error)}))
        return 2
    except Exception as error:
        print(json.dumps({"error": getattr(error, "reason", type(error).__name__)}))
        return 1
    finally:
        save_state(state)
    print(json.dumps(out, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
