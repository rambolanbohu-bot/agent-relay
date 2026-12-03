"""Build the decision file for `approvals.py create-decision` from an executor params file.

    python make_decision.py --params-file <...>.params.json --project-id P-POC2 \
        --operation-id OP-KIRO-P2-1 --out decision.json

The decision's operation_params are the params file verbatim, so the digest the approver
approves is exactly the digest `run.py execute` recomputes. This tool approves nothing:
it only writes JSON. The one-time token appears only when create-decision runs.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "executors"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "approvals"))
from approval_bridge import ACTION, params_digest  # noqa: E402


def build(params, project_id, operation_id, ttl=3600):
    if not isinstance(params, dict) or params.get("action") != ACTION:
        raise ValueError("not_an_executor_params_file")
    return {"project_id": project_id, "operation_id": operation_id, "operation_params": params,
            "options": ["dispatch", "skip"], "recommended_option": "dispatch",
            "evidence": ["task %s, spec sha256 %s" % (params["task_id"], params["spec_sha256"][:16]),
                         "target %s, trigger %s, executor %s" % (params["repo"], params["trigger"], params["executor"])],
            "cost": "Kiro credits: not readable by the tool, owner records them",
            "risk": "disposable private test repository; no merge, release or deploy is possible",
            "recommendation": "dispatch only if the repository and task text above are the ones you expect",
            "approver": "owner", "ttl_seconds": ttl}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--params-file", required=True)
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--operation-id", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--ttl", type=int, default=3600)
    args = parser.parse_args(argv)
    try:
        with open(args.params_file, "r", encoding="utf-8") as handle:
            params = json.load(handle)
        decision = build(params, args.project_id, args.operation_id, args.ttl)
        with open(args.out, "x", encoding="utf-8", newline="\n") as handle:
            json.dump(decision, handle, indent=2, sort_keys=True)
    except (OSError, ValueError) as error:
        print(json.dumps({"refused": str(error)}))
        return 1
    print(json.dumps({"decision_file": args.out, "params_digest": params_digest(params)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
