"""Executor registry, capability discovery and policy unit tests (core)."""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "executors"))
sys.path.insert(0, str(ROOT / "orchestrator"))
sys.path.insert(0, str(ROOT / "approvals"))

import policy  # noqa: E402
from executor_base import ExecutorError  # noqa: E402
from registry import ExecutorDescriptor, ExecutorRegistry, default_registry  # noqa: E402


class RegistryTests(unittest.TestCase):
    def test_discovery_lists_real_and_reserved_executors(self):
        found = {d["name"]: d for d in default_registry().discover()}
        self.assertEqual(sorted(found), ["codex", "kiro_cli", "kiro_web_github"])
        self.assertTrue(found["kiro_web_github"]["implemented"])
        caps = found["kiro_web_github"]["capabilities"]
        for never in ("merge", "auto_publish", "auto_deploy", "cancel"):
            self.assertIs(caps[never], False, never)
        self.assertEqual(caps["usage_reporting"], "manual_only")
        self.assertIs(caps["comment_trigger_verified"], False)
        self.assertIs(caps["label_trigger_verified"], False)

    def test_reserved_executors_cannot_be_created(self):
        registry = default_registry()
        for name in ("codex", "kiro_cli"):
            with self.assertRaises(ExecutorError) as ctx:
                registry.create(name, ledger_path=os.devnull)
            self.assertEqual(ctx.exception.reason, "executor_not_implemented")
        with self.assertRaises(ExecutorError) as ctx:
            registry.create("nope")
        self.assertEqual(ctx.exception.reason, "unknown_executor")

    def test_duplicate_registration_is_refused(self):
        registry = ExecutorRegistry()
        descriptor = ExecutorDescriptor("x", "s", False, {})
        registry.register(descriptor)
        with self.assertRaises(ExecutorError):
            registry.register(descriptor)

    def test_discovery_has_no_secrets_or_callables(self):
        text = repr(default_registry().discover())
        self.assertNotIn("function", text)
        self.assertNotIn("token", text.lower())


class PolicyTests(unittest.TestCase):
    D = ExecutorDescriptor("kiro_web_github", "s", True, {})

    def check(self, config, repo="poc/r", descriptor=D):
        return policy.check_submit(config, "kiro_web_github", repo, descriptor, "/nonexistent")[:2]

    def cfg(self, **entry):
        base = {"enabled": True, "poc_repos": ["poc/r"]}
        base.update(entry)
        return {"enabled": True, "executors": {"kiro_web_github": base}}

    def test_defaults_deny(self):
        self.assertEqual(self.check({"enabled": False, "executors": {}}), (False, "executors_disabled"))
        self.assertEqual(self.check({"enabled": True, "executors": {}}), (False, "executor_disabled"))
        self.assertEqual(self.check(self.cfg(enabled=False)), (False, "executor_disabled"))

    def test_poc_repo_only_when_unverified(self):
        self.assertEqual(self.check(self.cfg()), (True, "poc_repo_only"))
        self.assertEqual(self.check(self.cfg(), repo="other/r"), (False, "unverified_executor_poc_repos_only"))
        self.assertEqual(self.check(self.cfg(poc_repos=["rambolanbohu-bot/agent-relay"]),
                                    repo="rambolanbohu-bot/agent-relay"),
                         (False, "protected_repo_requires_verified_poc"))

    def test_unimplemented_and_malformed(self):
        self.assertEqual(self.check(self.cfg(), descriptor=ExecutorDescriptor("kiro_web_github", "s", False, {})),
                         (False, "executor_not_implemented"))
        self.assertEqual(self.check(self.cfg(), repo="not a repo"), (False, "bad_repo"))
        self.assertEqual(self.check(self.cfg(), descriptor=None), (False, "executor_not_implemented"))


if __name__ == "__main__":
    unittest.main()
