"""Reflex command-line interface (design doc S5).

Usage:
    reflex evaluate --spec spec.json --state state.json [--rules rules.json]
    reflex serve [--host 127.0.0.1] [--port 8000]
    reflex demo [--out PATH]

``evaluate`` builds a DecisionSpec from JSON, attaches a RulesBackend when
a rules file is given (a JSON list of rules, or ``{"rules": [...]}``), runs
the production ``reflex.core.cascade.Cascade`` (with the policy from
``--policy`` when given; cold start otherwise), and prints the
DecisionRecord JSON to stdout. Audit violations, if any, go to stderr.

``serve`` runs uvicorn (imported lazily) on ``create_app`` backed by a
fresh file-backed ``Store("reflex.db")``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from reflex.adapters.rules import RulesBackend
from reflex.core.backend import Backend
from reflex.core.cascade import Cascade
from reflex.core.policy import Policy
from reflex.core.spec import DecisionSpec
from reflex.observability import AuditLog, audit_records


def _load_json(path: str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _cmd_evaluate(args: argparse.Namespace) -> int:
    spec = DecisionSpec.model_validate(_load_json(args.spec))
    state = _load_json(args.state)
    if not isinstance(state, dict):
        raise ValueError("state file must contain a JSON object")
    backends: dict[str, Backend] = {}
    if args.rules:
        rules_doc = _load_json(args.rules)
        rules = rules_doc["rules"] if isinstance(rules_doc, dict) else rules_doc
        backend = RulesBackend(rules)
        backends[backend.tier] = backend
    policy = None
    if args.policy:
        policy = Policy.model_validate(_load_json(args.policy))
    audit_log = AuditLog()
    record = Cascade(spec, policy, backends, audit_log=audit_log).evaluate(state)
    violations = audit_records([record], {spec.id: spec})
    for violation in violations:
        print(f"audit violation: {violation}", file=sys.stderr)
    print(json.dumps(record.model_dump(mode="json")))
    return 0


def _cmd_demo(args: argparse.Namespace) -> int:
    """Run the job-watcher MVP end to end (examples/job-watcher/run.py)."""
    import subprocess

    run_py = Path(__file__).resolve().parent.parent / "examples" / "job-watcher" / "run.py"
    cmd = [sys.executable, str(run_py)]
    if args.out:
        cmd += ["--out", args.out]
    return subprocess.call(cmd)


def _cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn  # lazy: only needed when actually serving

    from reflex.api.app import create_app
    from reflex.storage import Store

    app = create_app(Store("reflex.db"))
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="reflex")
    sub = parser.add_subparsers(dest="command", required=True)

    p_eval = sub.add_parser("evaluate", help="evaluate one state against a spec")
    p_eval.add_argument("--spec", required=True, help="path to a DecisionSpec JSON file")
    p_eval.add_argument("--state", required=True, help="path to a state JSON file")
    p_eval.add_argument("--rules", default=None, help="optional path to a rules JSON file")
    p_eval.add_argument("--policy", default=None, help="optional path to a Policy JSON file")
    p_eval.set_defaults(func=_cmd_evaluate)

    p_demo = sub.add_parser("demo", help="run the job-watcher MVP end to end")
    p_demo.add_argument("--out", default=None, help="records JSONL output path")
    p_demo.set_defaults(func=_cmd_demo)

    p_serve = sub.add_parser("serve", help="serve the HTTP API")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000)
    p_serve.set_defaults(func=_cmd_serve)

    args = parser.parse_args(list(argv) if argv is not None else None)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
