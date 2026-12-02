"""Executor registry and capability discovery (RC15).

Only executors with ``implemented=True`` can be created. Codex and Kiro CLI
are reserved names so interfaces can be planned; creating them fails. No
capability is claimed that has not been exercised: ``verification`` stays
"unverified" until the PoC evidence in policy.py is accepted.
"""
from executor_base import ExecutorError


class ExecutorDescriptor:
    def __init__(self, name, summary, implemented, capabilities, factory=None):
        self.name, self.summary = name, summary
        self.implemented, self.capabilities, self.factory = implemented, capabilities, factory

    def describe(self):
        return {"name": self.name, "summary": self.summary,
                "implemented": self.implemented,
                "capabilities": dict(self.capabilities)}


class ExecutorRegistry:
    def __init__(self):
        self._items = {}

    def register(self, descriptor):
        if descriptor.name in self._items:
            raise ExecutorError("duplicate_executor_name")
        self._items[descriptor.name] = descriptor

    def get(self, name):
        return self._items.get(name)

    def names(self):
        return sorted(self._items)

    def discover(self):
        return [self._items[n].describe() for n in self.names()]

    def create(self, name, **kwargs):
        descriptor = self._items.get(name)
        if descriptor is None:
            raise ExecutorError("unknown_executor")
        if not descriptor.implemented or descriptor.factory is None:
            raise ExecutorError("executor_not_implemented")
        return descriptor.factory(**kwargs)


def default_registry():
    from kiro_github import KiroGitHubExecutor
    registry = ExecutorRegistry()
    registry.register(ExecutorDescriptor(
        "kiro_web_github",
        "Kiro Web through GitHub issues/PRs (dispatch by label or /kiro comment)",
        True,
        {"submit": True, "status": True, "collect": True, "cancel": False,
         "merge": False, "auto_publish": False, "auto_deploy": False,
         "usage_reporting": "manual_only", "triggers": ["label", "comment"],
         "verification": "unverified",
         "label_trigger_verified": False, "comment_trigger_verified": False,
         "needs_attention_visible_via_api": False,
         "public_repo_requires_opt_in": True},
        factory=KiroGitHubExecutor))
    registry.register(ExecutorDescriptor(
        "codex", "Reserved name. No implementation.", False,
        {"submit": False, "status": False, "collect": False}))
    registry.register(ExecutorDescriptor(
        "kiro_cli", "Reserved name. No implementation; not required or installed.", False,
        {"submit": False, "status": False, "collect": False}))
    return registry
