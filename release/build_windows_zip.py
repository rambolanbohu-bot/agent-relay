#!/usr/bin/env python3
"""Build Agent-Relay-v2.0.0-Windows.zip from this checkout (release tooling, not part of the app).

    python release/build_windows_zip.py --version 2.0.0 --out dist

Only an explicit allow-list of program files is packed (no relay_data, no tests, no logs, no
Chrome profile, no attachments, no caches). .bat files get CRLF line endings. Every packed file is
scanned for secrets / personal paths first; any hit stops the build. Writes the ZIP and
SHA256SUMS.txt files: one inside the ZIP (every other packed file), one next to it (the ZIP)."""
import argparse
import hashlib
import os
import re
import subprocess
import sys
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATE = (2026, 12, 6, 0, 0, 0)

FILES = [
    "start.bat", "start.sh", "LICENSE",
    "orchestrator/file_log.py", "orchestrator/locking.py", "transport/adapter.py",
    "experimental/rc15-devtools/devtools_probe.py", "experimental/rc15-devtools/devtools_diagnostics.py",
    "experimental/rc15-devtools/devtools_redact.py", "experimental/rc15-devtools/devtools_session.py",
    "relay_app/__init__.py", "relay_app/__main__.py", "relay_app/browser.py", "relay_app/engine.py",
    "relay_app/instance.py", "relay_app/meeting.py", "relay_app/platforms.py", "relay_app/registry.py",
    "relay_app/search.py", "relay_app/server.py", "relay_app/storage.py",
    "relay_app/package.json", "relay_app/package-lock.json",
    "relay_app/static/index.html", "relay_app/static/app.js", "relay_app/static/i18n.js",
    "relay_app/static/vendor/pico.min.css", "relay_app/static/vendor/marked.min.js",
    "relay_app/static/vendor/purify.min.js", "relay_app/static/vendor/LICENSE-pico.md",
    "relay_app/static/vendor/LICENSE-marked.md", "relay_app/static/vendor/LICENSE-dompurify",
]
TREES = ["relay_app/node_modules/chrome-devtools-mcp"]          # pinned official MCP server 1.15.0
DOCS = {                                                       # release documents -> place in the ZIP
    "release/README-Windows.md": "README.md",
    "release/使用说明.md": "使用说明.md",
    "release/CHANGELOG.md": "CHANGELOG.md",
    "release/KNOWN-LIMITATIONS.md": "KNOWN-LIMITATIONS.md",
    "release/DEPENDENCIES.md": "DEPENDENCIES.md",
    "relay_app/README.md": "docs/relay_app-README.md",
    "relay_app/ACCEPTANCE-V2.md": "docs/ACCEPTANCE-V2.md",
    "relay_app/RC15-RELIABILITY-REPORT.md": "docs/RC15-RELIABILITY-REPORT.md",
}
LICENSES = {
    "relay_app/node_modules/chrome-devtools-mcp/LICENSE": "licenses/chrome-devtools-mcp-LICENSE.txt",
    "relay_app/static/vendor/LICENSE-pico.md": "licenses/pico-LICENSE.md",
    "relay_app/static/vendor/LICENSE-marked.md": "licenses/marked-LICENSE.md",
    "relay_app/static/vendor/LICENSE-dompurify": "licenses/dompurify-LICENSE.txt",
}
SKIP = re.compile(r"(__pycache__|\.pyc$|/\.cache/|\.log$)")
SECRETS = [re.compile(p) for p in (
    r"ghp_[A-Za-z0-9]{30,}", r"github_pat_[A-Za-z0-9_]{40,}", r"sk-[A-Za-z0-9]{32,}", r"AKIA[0-9A-Z]{16}",
    r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----", r"xox[bap]-[A-Za-z0-9-]{20,}",
    r"/projects/sandbox", r"[Cc]:\\\\Users\\\\[A-Za-z]", r"rambolanbohu@", r"\.rc15-real")]


def gather():
    out = [(f, f) for f in FILES]
    for t in TREES:
        for root, _, names in os.walk(os.path.join(REPO, t)):
            for n in sorted(names):
                rel = os.path.relpath(os.path.join(root, n), REPO).replace(os.sep, "/")
                if not SKIP.search(rel):
                    out.append((rel, rel))
    out += list(DOCS.items()) + list(LICENSES.items())
    return sorted(set(out), key=lambda x: x[1])


def scan(rel, data):
    if rel.startswith("relay_app/node_modules/"):          # third-party bundle: only real credentials
        pats = SECRETS[:6]
    else:
        pats = SECRETS
    text = data.decode("utf-8", "ignore")
    return [p.pattern for p in pats if p.search(text)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", required=True)
    ap.add_argument("--out", default="dist")
    ap.add_argument("--code-commit", default="", help="refuse to build unless program files equal this commit")
    a = ap.parse_args()
    commit = subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    top = "Agent-Relay-v%s-Windows/" % a.version
    os.makedirs(a.out, exist_ok=True)
    zpath = os.path.join(a.out, "Agent-Relay-v%s-Windows.zip" % a.version)
    sums, hits = [], []
    entries = []
    for src, dst in gather():
        with open(os.path.join(REPO, src), "rb") as f:
            data = f.read()
        if dst.endswith(".bat"):
            data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        h = scan(src, data)
        if h:
            hits.append((src, h))
        entries.append((top + dst, data))
    version = "Agent Relay %s\nrelease commit %s (tag v%s)\n" % (a.version, commit, a.version)
    if a.code_commit:
        changed = subprocess.run(["git", "-C", REPO, "diff", "--name-only", a.code_commit, "--"]
                                 + [f for f in FILES if not f.endswith(".md")], capture_output=True, text=True)
        if changed.returncode or changed.stdout.strip():
            print("program files differ from %s: %s" % (a.code_commit, changed.stdout.split()))
            sys.exit(1)
        version += "application code identical to commit %s\n" % a.code_commit
    version = version.encode()
    entries.append((top + "VERSION.txt", version))
    if hits:
        for src, h in hits:
            print("SENSITIVE PATTERN in %s: %s" % (src, h))
        sys.exit(1)
    for name, data in sorted(entries):
        sums.append("%s  %s" % (hashlib.sha256(data).hexdigest(), name[len(top):]))
    entries.append((top + "SHA256SUMS.txt", ("\n".join(sums) + "\n").encode()))   # every other file
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, data in sorted(entries):
            zi = zipfile.ZipInfo(name, DATE)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = (0o755 if name.endswith(".sh") else 0o644) << 16
            z.writestr(zi, data)
    zh = hashlib.sha256(open(zpath, "rb").read()).hexdigest()
    with open(os.path.join(a.out, "SHA256SUMS.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("%s  %s\n" % (zh, os.path.basename(zpath)))
    print(zpath, os.path.getsize(zpath), zh, "files", len(entries))


if __name__ == "__main__":
    main()
