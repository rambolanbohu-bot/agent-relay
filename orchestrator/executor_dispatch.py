"""Executor dispatch for run.py (RC15). Disabled by default.

All external task submission goes through ``submit`` and therefore through
the RC14 Human Approval Gate (ApprovalStore.check_execution): local approval
page only, bound to executor, repository, task content hash, trigger and
operation scope, single use. Chat text can never reach this path because the
task text is read from a file whose SHA-256 is part of the approved params.

The ``executors`` package is imported lazily inside each call. If it is
missing or broken, only executor commands fail; discussion, send/receive,
write_file execution and every other run.py command are unaffected.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
EXECUTORS_DIR = os.path.normpath(os.path.join(HERE, "..", "executors"))
EXECUTOR_ACTION = "executor_task"
PARAM_KEYS = {"action", "executor", "repo", "task_id", "title", "spec_file",
              "spec_sha256", "trigger", "scope"}
RELEASE_ACTION = "executor_release"
RELEASE_KEYS = {"action", "executor", "repo", "task_id", "spec_file", "spec_sha256", "reason"}


class Unavailable(Exception):
    pass


def _read_text(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def _modules():
    """Import the executors package on demand. Raises Unavailable."""
    try:
        if EXECUTORS_DIR not in sys.path:
            sys.path.insert(0, EXECUTORS_DIR)
        import approval_bridge, audit, executor_base, policy, protection, registry, supervision, usage  # noqa: E401
    except Exception:
        raise Unavailable("executors_unavailable") from None
    return type("M", (), dict(approval_bridge=approval_bridge, audit=audit,
                              executor_base=executor_base, policy=policy, protection=protection,
                              registry=registry, supervision=supervision, usage=usage))


def _paths(runner):
    base = os.path.join(runner.state_dir, "executors")
    return {"config": os.path.join(runner.state_dir, "executors.json"),
            "dir": base, "audit": os.path.join(base, "audit.jsonl"),
            "usage": os.path.join(base, "usage.jsonl"),
            "ledger": lambda name: os.path.join(base, name + ".jsonl")}


def _refuse(reason, **extra):
    out = {"status": "refused", "reason": reason}
    out.update(extra)
    return 1, out


def _project_file(runner, project_id, rel):
    """Resolve a project-relative path; None when it escapes the project."""
    project_dir = os.path.join(runner.state_dir, "projects", project_id)
    if not isinstance(rel, str) or not rel or os.path.isabs(rel):
        return None
    target = os.path.normpath(os.path.join(project_dir, rel))
    if os.path.commonpath([project_dir, target]) != project_dir:
        return None
    return target


def _context(runner, project_id, params, require_spec=True, keys=PARAM_KEYS, action=EXECUTOR_ACTION):
    """Validate params against policy and build (executor, spec). Returns
    (ctx, None) or (None, (code, payload)). Consumes no approval."""
    try:
        m = _modules()
    except Unavailable as error:
        return None, _refuse(str(error))
    if not isinstance(params, dict) or set(params) != keys \
            or params.get("action") != action:
        return None, _refuse("bad_executor_params")
    paths = _paths(runner)
    config = m.policy.load_config(paths["config"])
    registry = getattr(runner, "executor_registry", None) or m.registry.default_registry()
    name = params["executor"]
    allowed, reason, entry = m.policy.check_submit(
        config, name, params["repo"], registry.get(name), runner.skill_root)
    if not allowed:
        return None, _refuse(reason)
    trigger = params.get("trigger", entry.get("trigger", "label"))
    if trigger != entry.get("trigger", "label"):
        return None, _refuse("trigger_not_configured")
    os.makedirs(paths["dir"], exist_ok=True)
    audit = m.audit.AuditLog(paths["audit"])
    usage = m.usage.UsageLedger(paths["usage"])
    ok, why = usage.budget_ok(paths["ledger"](name), name, entry.get("credit_budget"))
    if not ok:
        return None, _refuse(why)
    kwargs = dict(ledger_path=paths["ledger"](name), audit=audit,
                  trigger=trigger, allow_public_repo=bool(entry.get("allow_public_repo")),
                  max_open_per_repo=int(entry.get("max_open_per_repo", 1)),
                  stall_after_seconds=int(entry.get("stall_after_seconds", 3600)))
    api = getattr(runner, "executor_api", None)
    if api is not None:
        kwargs["api"] = api
    clock = getattr(runner, "executor_clock", None)
    if clock is not None:
        kwargs["clock"] = clock
    try:
        executor = registry.create(name, **kwargs)
    except m.executor_base.ExecutorError as error:
        return None, _refuse(error.reason)
    if action == EXECUTOR_ACTION and params["scope"] != executor.scope(trigger):
        return None, _refuse("scope_mismatch")
    ctx = {"m": m, "executor": executor, "name": name, "audit": audit, "policy_reason": reason,
           "usage": usage, "paths": paths, "trigger": trigger, "spec": None}
    if require_spec:
        return _with_spec(runner, project_id, ctx, params)
    return ctx, None


def _with_spec(runner, project_id, ctx, params):
    m = ctx["m"]
    path = _project_file(runner, project_id, params["spec_file"])
    if path is None:
        return None, _refuse("bad_spec_path")
    try:
        text = _read_text(path)
    except (OSError, UnicodeError):
        return None, _refuse("spec_unreadable")
    try:
        # Release params carry no title (it is not part of the hash or the intent).
        spec = m.executor_base.TaskSpec(params["task_id"], params["repo"],
                                        params.get("title", "operator release"),
                                        text, project_id=project_id)
    except m.executor_base.ExecutorError as error:
        return None, _refuse(error.reason)
    if spec.spec_sha256 != params["spec_sha256"]:
        return None, _refuse("spec_hash_mismatch")
    ctx["spec"] = spec
    return ctx, None


def _live_protection(ctx, repo):
    """Formal (verified) executor only: default-branch protection must be in force NOW.
    Old evidence is never reused. Runs before any approval is consumed."""
    api = getattr(ctx["executor"], "api", None)
    if api is None:
        return {"status": "UNVERIFIABLE", "reason": "executor_has_no_repository_api"}
    return ctx["m"].protection.verify_branch_protection(api, repo)


def submit(runner, project_id, decision_id, operation_id, params):
    """Called from Runner.execute for action executor_task, BEFORE the
    approval is consumed. Local policy refusals therefore never burn it."""
    ctx, refusal = _context(runner, project_id, params)
    if refusal:
        return refusal
    m, spec = ctx["m"], ctx["spec"]
    expected = m.approval_bridge.operation_params(
        spec, ctx["name"], ctx["trigger"], params["scope"], params["title"], params["spec_file"])
    if expected != params:
        return _refuse("params_do_not_match_spec")
    if ctx["policy_reason"] == "verified_executor":
        live = _live_protection(ctx, spec.repo)
        ctx["audit"]("protection_checked", repo=spec.repo, status=live["status"])
        if live["status"] != "VERIFIED":
            return _refuse("branch_protection_not_enforced", protection_status=live["status"],
                           protection_reason=live.get("reason"))
    ctx["executor"]._authorizer = m.approval_bridge.make_authorizer(
        runner.approval_store, decision_id, operation_id, params)
    try:
        handle = ctx["executor"].submit(spec)
    except m.executor_base.NotAuthorized:
        return _refuse("approval_refused", decision_id=decision_id)
    except m.executor_base.ExecutorError as error:
        uncertain = not (getattr(error, "definitely_not_sent", False)
                         or error.reason in ("open_task_limit", "duplicate_submission"))
        payload = {"status": "uncertain" if uncertain else "refused", "reason": error.reason,
                   "task_id": spec.task_id}
        if uncertain:
            payload["instruction"] = ("Outcome unknown. Do NOT resubmit. Run "
                                      "executor-reconcile, then check the remote repository.")
        return 1, payload
    runner._append_executor_record(project_id, ctx["name"], spec.task_id, decision_id)
    return 0, {"status": "submitted", "executor": ctx["name"], "task_id": spec.task_id,
               "repo": spec.repo, "issue": handle.get("issue"), "state": "SUBMITTED",
               "note": "Dispatched only. Review and merge stay manual; nothing is merged, "
                       "released or deployed by Agent Relay."}


def list_executors(runner):
    try:
        m = _modules()
    except Unavailable as error:
        return 1, {"status": "unavailable", "reason": str(error)}
    config = m.policy.load_config(_paths(runner)["config"])
    return 0, {"executors_enabled": config.get("enabled") is True,
               "configured": sorted(config.get("executors", {})),
               "available": m.registry.default_registry().discover()}


def prepare(runner, project_id, executor, repo, title, task_id, spec_source, trigger):
    """Write the task spec and the exact params an approver must approve.
    Performs no external action and approves nothing."""
    try:
        m = _modules()
        text = _read_text(spec_source)
    except Unavailable as error:
        return _refuse(str(error))
    except (OSError, UnicodeError):
        return _refuse("spec_unreadable")
    try:
        spec = m.executor_base.TaskSpec(task_id, repo, title, text, project_id=project_id)
    except m.executor_base.ExecutorError as error:
        return _refuse(error.reason)
    config = m.policy.load_config(_paths(runner)["config"])
    registry = getattr(runner, "executor_registry", None) or m.registry.default_registry()
    allowed, reason, entry = m.policy.check_submit(
        config, executor, repo, registry.get(executor), runner.skill_root)
    if not allowed:
        return _refuse(reason)
    if trigger != entry.get("trigger", "label"):
        return _refuse("trigger_not_configured")
    scope = registry.create(executor, ledger_path=os.devnull, trigger=trigger).scope(trigger)
    rel = os.path.join("executor", task_id + ".spec.md")
    spec_path = _project_file(runner, project_id, rel)
    os.makedirs(os.path.dirname(spec_path), exist_ok=True)
    with open(spec_path, "x", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    params = m.approval_bridge.operation_params(spec, executor, trigger, scope, spec.title,
                                                rel.replace(os.sep, "/"))
    params_path = _project_file(runner, project_id, os.path.join("executor", task_id + ".params.json"))
    with open(params_path, "x", encoding="utf-8", newline="\n") as handle:
        json.dump(params, handle, ensure_ascii=False, sort_keys=True, indent=2)
    return 0, {"status": "prepared", "task_id": task_id, "spec_sha256": spec.spec_sha256,
               "params_digest": m.approval_bridge.params_digest(params),
               "params_file": os.path.relpath(params_path, runner.state_dir),
               "next": "Create a decision whose operation_params equal this params file, "
                       "approve it on the local approval page, then run execute."}


def _handle_for(ctx, spec):
    m = ctx["m"]
    import file_log
    handle = None
    for rec in file_log.read_records(ctx["paths"]["ledger"](ctx["name"])):
        if rec.get("kind") == "executor_handle" and rec.get("message_id") == spec.message_id:
            handle = rec["handle"]
    return handle


def read_only(runner, project_id, params, action):
    """status / collect / reconcile for an already prepared task."""
    ctx, refusal = _context(runner, project_id, params)
    if refusal:
        return refusal
    spec, executor = ctx["spec"], ctx["executor"]
    try:
        if action == "reconcile":
            return 0, {"status": "reconciled", "result": executor.reconcile(spec),
                       "task_id": spec.task_id}
        handle = _handle_for(ctx, spec)
        if handle is None:
            return _refuse("no_handle_for_task", task_id=spec.task_id)
        if action == "status":
            return 0, dict(executor.status(handle, spec.message_id), task_id=spec.task_id)
        return 0, dict(executor.collect(handle, spec.message_id), task_id=spec.task_id)
    except ctx["m"].executor_base.ExecutorError as error:
        return 1, {"status": "error", "reason": error.reason}


def usage_record(runner, executor, task_id, amount, note):
    try:
        m = _modules()
        paths = _paths(runner)
        os.makedirs(paths["dir"], exist_ok=True)
        m.usage.UsageLedger(paths["usage"]).record(executor, task_id, amount, note=note)
    except Unavailable as error:
        return _refuse(str(error))
    except m.executor_base.ExecutorError as error:
        return _refuse(error.reason)
    return 0, {"status": "recorded", "source": "manual_observation"}


def usage_summary(runner, executor):
    try:
        m = _modules()
    except Unavailable as error:
        return _refuse(str(error))
    paths = _paths(runner)
    ledger = m.usage.UsageLedger(paths["usage"])
    return 0, {"executor": executor, "unit": "credits", "total": ledger.total(executor),
               "entries": len(ledger.entries(executor)),
               "unaccounted_tasks": ledger.unaccounted(paths["ledger"](executor), executor),
               "source_note": "manual observations only; no API usage source is verified"}


def monitor(runner, executor_name, total_budget):
    """One bounded, read-only supervision pass (heartbeat, stall/timeout detection,
    status polling, reconcile hints). Safe to call repeatedly from a scheduler;
    each call resumes from the ledger. It never submits or changes anything remote."""
    try:
        m = _modules()
    except Unavailable as error:
        return _refuse(str(error))
    paths = _paths(runner)
    config = m.policy.load_config(paths["config"])
    entry = (config.get("executors") or {}).get(executor_name)
    if config.get("enabled") is not True or not isinstance(entry, dict) or entry.get("enabled") is not True:
        return _refuse("executor_disabled")
    registry = getattr(runner, "executor_registry", None) or m.registry.default_registry()
    kwargs = dict(ledger_path=paths["ledger"](executor_name), audit=m.audit.AuditLog(paths["audit"]),
                  trigger=entry.get("trigger", "label"))
    if getattr(runner, "executor_api", None) is not None:
        kwargs["api"] = runner.executor_api
    clock = getattr(runner, "executor_clock", None)
    if clock is not None:
        kwargs["clock"] = clock
    try:
        executor = registry.create(executor_name, **kwargs)
    except m.executor_base.ExecutorError as error:
        return _refuse(error.reason)
    if not os.path.exists(paths["ledger"](executor_name)):
        return 0, {"tasks": [], "deferred_to_next_pass": [], "note": "no tasks recorded"}
    mon = m.supervision.TaskMonitor(
        paths["ledger"](executor_name), clock=clock or __import__("time").time,
        stale_after=int(entry.get("stale_after_seconds", 900)),
        task_timeout=int(entry.get("task_timeout_seconds", 21600)),
        max_poll_failures=int(entry.get("max_poll_failures", 3)),
        poll_budget=float(entry.get("poll_budget_seconds", 20)), audit=kwargs["audit"])
    return 0, mon.sweep(executor, total_budget=total_budget)


# -- operator release of provably unsent tasks (candidate 2, P0-B) ------------
def _release_ctx(runner, project_id, params):
    ctx, refusal = _context(runner, project_id, params, keys=RELEASE_KEYS, action=RELEASE_ACTION)
    if refusal:
        return None, refusal
    return ctx, None


def prepare_release(runner, project_id, task_params_file, reason):
    """Write the exact release params an approver must approve. Read-only check first:
    an ineligible task gets no params file. Approves nothing, changes no ledger."""
    try:
        with open(task_params_file, "r", encoding="utf-8") as handle:
            task = json.load(handle)
    except (OSError, ValueError):
        return _refuse("task_params_unreadable")
    ctx, refusal = _context(runner, project_id, task)
    if refusal:
        return refusal
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 160:
        return _refuse("bad_release_reason")
    try:
        eligible, why = ctx["executor"].release_check(ctx["spec"])
    except ctx["m"].executor_base.ExecutorError as error:
        return _refuse(error.reason)
    if not eligible:
        return _refuse(why, task_id=ctx["spec"].task_id)
    params = ctx["m"].approval_bridge.release_params(ctx["spec"], ctx["name"], task["spec_file"],
                                                     reason.strip())
    rel = os.path.join("executor", ctx["spec"].task_id + ".release.params.json")
    path = _project_file(runner, project_id, rel)
    try:
        with open(path, "x", encoding="utf-8", newline="\n") as handle:
            json.dump(params, handle, ensure_ascii=False, sort_keys=True, indent=2)
    except FileExistsError:
        return _refuse("release_params_already_prepared")
    return 0, {"status": "release_prepared", "task_id": ctx["spec"].task_id,
               "params_file": os.path.relpath(path, runner.state_dir),
               "params_digest": ctx["m"].approval_bridge.params_digest(params),
               "next": "Approve a decision with exactly these params on the local approval page, "
                       "then run execute with them."}


def release_check(runner, project_id, params):
    """Read-only eligibility for an operator release (task params or release params)."""
    keys, action = (RELEASE_KEYS, RELEASE_ACTION) if isinstance(params, dict) and \
        params.get("action") == RELEASE_ACTION else (PARAM_KEYS, EXECUTOR_ACTION)
    ctx, refusal = _context(runner, project_id, params, keys=keys, action=action)
    if refusal:
        return refusal
    try:
        eligible, why = ctx["executor"].release_check(ctx["spec"])
    except ctx["m"].executor_base.ExecutorError as error:
        return _refuse(error.reason)
    return 0, {"task_id": ctx["spec"].task_id, "eligible": eligible, "reason": why,
               "note": "Read-only. A task with a write-attempt marker is never releasable: "
                       "use executor-reconcile and the remote repository."}


def release(runner, project_id, decision_id, operation_id, params):
    """Called from Runner.execute for action executor_release (execution mode only)."""
    ctx, refusal = _release_ctx(runner, project_id, params)
    if refusal:
        return refusal
    m, spec = ctx["m"], ctx["spec"]
    authorize = m.approval_bridge.make_release_authorizer(
        runner.approval_store, decision_id, operation_id, params)
    try:
        result = ctx["executor"].release(spec, authorize, params["reason"])
    except m.executor_base.NotAuthorized:
        return _refuse("approval_refused", decision_id=decision_id)
    except m.executor_base.ExecutorError as error:
        return _refuse(error.reason, task_id=spec.task_id)
    return 0, dict(result, status="released", decision_id=decision_id)
