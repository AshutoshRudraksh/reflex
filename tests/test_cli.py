import json

from reflex.cli import main


def _write(tmp_path, name, obj):
    path = tmp_path / name
    path.write_text(json.dumps(obj), encoding="utf-8")
    return str(path)


def test_cli_evaluate_with_rules(tmp_path, capsys):
    spec = _write(
        tmp_path,
        "spec.json",
        {"id": "gate.check", "version": "1.0.0", "type": "boolean", "mode": "active"},
    )
    state = _write(tmp_path, "state.json", {"title": "Eng"})
    rules = _write(
        tmp_path,
        "rules.json",
        [{"field": "title", "op": "exists", "answer": True, "name": "has-title"}],
    )
    # v0.2 A2: the CLI runs the production Cascade, which never accepts
    # without a policy (the deleted api/runner mirror accepted
    # unconditionally). The test now passes the accepting policy the
    # old mirror implied, via the new --policy flag; assertions below
    # are unchanged.
    policy = _write(
        tmp_path,
        "policy.json",
        {"id": "p", "version": "1", "spec_id": "gate.check", "accept_answers": [True]},
    )
    rc = main(["evaluate", "--spec", spec, "--state", state, "--rules", rules, "--policy", policy])
    assert rc == 0
    record = json.loads(capsys.readouterr().out)
    assert record["spec_id"] == "gate.check"
    assert record["accepted"] is True
    assert record["answer"] is True
    assert record["action"] == "allow"
    assert record["attempts"][0]["backend_name"] == "rules"


def test_cli_evaluate_without_rules_abstains(tmp_path, capsys):
    spec = _write(
        tmp_path,
        "spec.json",
        {"id": "gate.check", "version": "1.0.0", "type": "boolean", "mode": "active"},
    )
    state = _write(tmp_path, "state.json", {"title": "Eng"})
    rc = main(["evaluate", "--spec", spec, "--state", state])
    assert rc == 0
    record = json.loads(capsys.readouterr().out)
    assert record["accepted"] is False
    assert record["answer"] is None
    assert record["action"] == "ask"
