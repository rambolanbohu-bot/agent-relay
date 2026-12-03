"""Simulated GitHub REST behind the ``gh api`` runner interface.

NOT real GitHub and NOT real Kiro. Models only what the executor reads.
"""
import json
import re


class FakeGitHub:
    def __init__(self, private=True, push=True, protected=True, default="main"):
        self.repo = {"private": private, "permissions": {"push": push},
                     "default_branch": default}
        self.protected = protected
        self.issues, self.pulls, self.comments, self.files = [], [], [], {}
        self.log = []                  # (method, path)
        self.fail_next_post = None     # ("http", 422) | ("lost", None) | ("timeout", None)
        self.check_runs = {}
        self.issue_comments = {}   # issue number -> list of comment dicts (as returned by GET)
        # Classic branch protection as GET .../branches/<b>/protection returns it.
        # protection_error: 403 (plan does not offer it), 404 (not protected), or None.
        self.protection = full_protection() if protected else None
        self.protection_error = None if protected else 404
        self.rules = []

    def runner(self, args, input_text=None):
        assert args[0] == "api"
        method, path = args[2], args[3]
        body = json.loads(input_text) if input_text else None
        self.log.append((method, path))
        if method == "POST" and self.fail_next_post:
            kind, code = self.fail_next_post
            self.fail_next_post = None
            if kind == "timeout":
                import subprocess
                raise subprocess.TimeoutExpired("gh", 30)
            if kind == "lost":   # server created it, response never arrived
                self._create_issue(body)
                return 1, "", "gh: connection reset"
            return 1, json.dumps({"message": "x", "status": str(code)}), "gh: (HTTP %d)" % code
        if method == "POST" and path.endswith("/issues"):
            return 0, json.dumps(self._create_issue(body)), ""
        if method == "POST" and path.endswith("/comments"):
            self.comments.append(body)
            return 0, "{}", ""
        if re.fullmatch(r"repos/[^/]+/[^/]+", path):
            return 0, json.dumps(self.repo), ""
        if re.fullmatch(r"repos/[^/]+/[^/]+/branches/[^/]+/protection", path):
            if self.protection_error:
                code = self.protection_error
                message = "Upgrade to GitHub Pro" if code == 403 else "Branch not protected"
                return 1, json.dumps({"message": message, "status": str(code)}), "gh: (HTTP %d)" % code
            return 0, json.dumps(self.protection), ""
        if re.fullmatch(r"repos/[^/]+/[^/]+/rules/branches/[^/]+", path):
            return 0, json.dumps(self.rules), ""
        if "/branches/" in path:
            return 0, json.dumps({"protected": self.protected}), ""
        m = re.fullmatch(r"repos/[^/]+/[^/]+/issues/(\d+)/comments(\?.*)?", path)
        if m and method == "GET":
            return 0, json.dumps(self.issue_comments.get(int(m.group(1)), [])), ""
        m = re.fullmatch(r"repos/[^/]+/[^/]+/issues/(\d+)", path)
        if m:
            return 0, json.dumps(next(i for i in self.issues if i["number"] == int(m.group(1)))), ""
        if "/issues" in path:
            return 0, json.dumps([i for i in self.issues]), ""
        m = re.fullmatch(r"repos/[^/]+/[^/]+/pulls/(\d+)/files.*", path)
        if m:
            return 0, json.dumps(self.files.get(int(m.group(1)), [])), ""
        m = re.fullmatch(r"repos/[^/]+/[^/]+/pulls/(\d+)", path)
        if m:
            return 0, json.dumps(next(p for p in self.pulls if p["number"] == int(m.group(1)))), ""
        if "/pulls" in path:
            return 0, json.dumps(self.pulls), ""
        m = re.search(r"/commits/([0-9a-f]+)/check-runs", path)
        if m:
            return 0, json.dumps({"check_runs": self.check_runs.get(m.group(1), [])}), ""
        raise AssertionError("unhandled " + method + " " + path)

    def _create_issue(self, body):
        issue = {"number": len(self.issues) + 1, "state": "open", "comments": 0,
                 "title": body["title"], "body": body["body"],
                 "labels": [{"name": n} for n in body.get("labels", [])]}
        self.issues.append(issue)
        return issue

    def kiro_starts(self, number, session="c14629f2-977d-4e87-9130-aaa2a8682fa2"):
        """Kiro's observed start signal: a comment from its bot with a session link."""
        self.issue_comments.setdefault(number, []).append(
            {"user": {"login": "kiro-agent[bot]", "type": "Bot"},
             "body": "Taking a look.\n<a href=\"https://app.kiro.dev/session/%s\">View</a>" % session})

    def add_pr(self, number, body, head_ref="kiro/feature-1", state="open",
               merged=False, base_ref="main", repo="o/r", files=(), sha="abc1234"):
        self.pulls.append({
            "number": number, "state": state, "merged": merged,
            "merged_at": "2026-12-03T00:00:00Z" if merged else None, "draft": False,
            "title": "Kiro: work", "body": body, "html_url": "https://github.com/o/r/pull/%d" % number,
            "head": {"ref": head_ref, "sha": sha, "repo": {"full_name": repo}},
            "base": {"ref": base_ref, "repo": {"full_name": "o/r"}}})
        self.files[number] = [{"filename": f} for f in files]


def full_protection(**over):
    prot = {"required_pull_request_reviews": {"required_approving_review_count": 1},
            "enforce_admins": {"enabled": True},
            "allow_force_pushes": {"enabled": False},
            "allow_deletions": {"enabled": False}}
    prot.update(over)
    return prot
