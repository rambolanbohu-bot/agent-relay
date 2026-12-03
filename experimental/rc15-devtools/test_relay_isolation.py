"""RC15 must stay separate from the RC14 relay and in sync with its selectors."""
import ast
import re
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RC15_MODULES = sorted(p for p in HERE.glob("*.py") if not p.name.startswith("test_"))
RELAY_PACKAGES = ("orchestrator", "transport", "approvals", "install", "uninstall")


def imports_of(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


class IsolationTests(unittest.TestCase):
    def test_rc15_modules_do_not_import_relay_core(self):
        for path in RC15_MODULES:
            self.assertFalse(imports_of(path) & set(RELAY_PACKAGES), path.name)

    def test_rc15_modules_do_not_reference_relay_state_or_secrets(self):
        for path in RC15_MODULES:
            source = path.read_text(encoding="utf-8")
            for forbidden in ("approval_pin", "inbox.jsonl", "outbox.jsonl",
                              "native_host/", "state/"):
                self.assertNotIn(forbidden, source, path.name + ":" + forbidden)

    def test_relay_core_does_not_import_rc15_diagnostics(self):
        """The DevTools diagnostics are not part of the relay or the executors."""
        for path in ROOT.rglob("*.py"):
            rel = path.relative_to(ROOT).parts
            if rel[0] in ("experimental", ".git", "build", "candidate"):
                continue
            names = imports_of(path)
            self.assertFalse(names & {"devtools_probe", "devtools_session",
                                      "devtools_diagnostics", "devtools_redact",
                                      "devtools_evidence", "devtools_diagnose"},
                             str(path.relative_to(ROOT)))

    def test_no_shell_true_and_no_dependency_installation(self):
        for path in RC15_MODULES:
            source = path.read_text(encoding="utf-8")
            self.assertNotRegex(source, r"shell\s*=\s*True", path.name)
            for needle in ("npm install", "pip install", "npx "):
                self.assertNotIn(needle, source, path.name)

    def test_rc15_files_excluded_from_runtime_distribution_markers(self):
        # README Gate 6: developer tooling stays out of CWS / portable builds.
        manifest = (ROOT / "transport/extension/manifest.json").read_text(encoding="utf-8")
        self.assertNotIn("debugger", manifest)
        self.assertNotIn("devtools", manifest.lower())

    def test_extension_manifest_permissions_unchanged(self):
        import json
        data = json.loads((ROOT / "transport/extension/manifest.json").read_text(encoding="utf-8"))
        # Exact set. "storage" is the approved P0-A reconnect-budget fix
        # (chrome.storage.session); diagnostics still add nothing.
        self.assertEqual(sorted(data["permissions"]), ["nativeMessaging", "storage", "tabs"])
        self.assertEqual(sorted(data["host_permissions"]),
                         ["https://chatgpt.com/*", "https://muse.ai/*"])


class McpFailureDoesNotAffectRelayTests(unittest.TestCase):
    def test_diagnostics_failure_leaves_no_state_and_relay_still_works(self):
        import json
        import os
        import subprocess
        import sys
        import tempfile
        env = dict(os.environ, PATH=os.devnull)  # no node, no gh, nothing but this interpreter
        with tempfile.TemporaryDirectory() as tmp:
            bad = subprocess.run(
                [sys.executable, str(HERE / "devtools_diagnose.py"), "--node", os.path.join(tmp, "nonode"),
                 "--entry", os.path.join(tmp, "x.js"), "--extension-id", "a" * 32,
                 "--environment", "simulated"], cwd=tmp, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(bad.returncode, 2)
            self.assertEqual(os.listdir(tmp), [])  # nothing written anywhere
            root = os.path.join(tmp, "skill")
            ok = subprocess.run([sys.executable, str(ROOT / "orchestrator" / "run.py"), "--skill-root", root,
                                 "create", "--topic", "still works", "--project-id", "P-IND"],
                                cwd=tmp, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(ok.returncode, 0, ok.stderr)
            status = subprocess.run([sys.executable, str(ROOT / "orchestrator" / "run.py"), "--skill-root", root,
                                     "status", "--project-id", "P-IND"],
                                    cwd=tmp, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(status.returncode, 0, status.stderr)
            self.assertEqual(json.loads(status.stdout)["project_id"], "P-IND")


class SelectorDriftTests(unittest.TestCase):
    """The fixed DOM script must keep matching what content.js really uses."""

    def test_selectors_exist_in_content_js(self):
        import devtools_diagnostics as dd
        source = (ROOT / "transport/extension/content.js").read_text(encoding="utf-8")
        for site in (dd.CHATGPT, dd.MUSE):
            for group, selectors in site.items():
                for selector in selectors:
                    self.assertIn(selector, source, group + ":" + selector)

    def test_host_signal_strings_exist_in_background_js(self):
        source = (ROOT / "transport/extension/background.js").read_text(encoding="utf-8")
        for needle in ("[agent-relay-adapter] ", "native host disconnected: ",
                       "native host connected", "reconnect attempt "):
            self.assertIn(needle, source)

    def test_production_host_name_matches_documented_value(self):
        source = (ROOT / "transport/extension/background.js").read_text(encoding="utf-8")
        self.assertRegex(source, r'HOST_NAME\s*=\s*"com\.agentrelay\.host"')

    def test_extension_id_file_matches_manifest_key(self):
        import base64
        import hashlib
        import json
        manifest = json.loads((ROOT / "transport/extension/manifest.json").read_text(encoding="utf-8"))
        digest = hashlib.sha256(base64.b64decode(manifest["key"])).hexdigest()[:32]
        derived = "".join(chr(ord("a") + int(c, 16)) for c in digest)
        recorded = (ROOT / "transport/extension/EXTENSION_ID.txt").read_text(encoding="utf-8").strip()
        self.assertEqual(derived, recorded)
        self.assertRegex(recorded, r"^[a-p]{32}$")


if __name__ == "__main__":
    unittest.main()
