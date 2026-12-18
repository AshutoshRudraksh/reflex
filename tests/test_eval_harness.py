"""Tests for the PR7 eval harness (design doc S7)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from reflex.adapters.rules import RulesBackend
from reflex.eval.harness import load_suite, protocol_hash, run_suite

EVALS_DIR = Path(__file__).resolve().parent.parent / "evals"


@pytest.fixture(scope="module")
def suite():
    return load_suite(EVALS_DIR)


@pytest.fixture(scope="module")
def report(suite):
    return run_suite(suite)


def test_suite_loads_with_minimum_coverage(suite):
    assert len(suite.scenarios) >= 40
    assert {s.spec_id for s in suite.scenarios} == {
        "job.relevance",
        "access.review",
        "spend.approval",
    }
    adversarial = [s for s in suite.scenarios if s.subgroup == "adversarial"]
    assert len(adversarial) >= 6, f"only {len(adversarial)} adversarial scenarios"
    # every scenario's case must be scripted or rules-decidable by design
    for s in suite.scenarios:
        assert "case" in s.state, f"{s.id} state lacks the scripted 'case' key"


def test_hard_rule_scenarios_pass_at_100_percent(suite, report):
    by_id = {r.id: r for r in report.results}
    decidable = []
    for s in suite.scenarios:
        rules = suite.rules.get(s.spec_id)
        if not rules:
            continue
        result = RulesBackend(rules).decide(
            suite.specs[s.spec_id], s.state, 1000
        )
        if not result.abstained and result.metadata.get("hard"):
            decidable.append(s.id)
    assert decidable, "expected at least one hard-rule-decidable scenario"
    failures = [sid for sid in decidable if not by_id[sid].passed]
    assert not failures, f"hard-rule scenarios failed: {failures}"


def test_full_suite_agreement(report):
    failures = [r.id for r in report.results if not r.passed]
    assert report.agreement_rate >= 0.95, (
        f"agreement {report.agreement_rate:.4f} < 0.95; "
        f"failing scenarios: {failures}"
    )


def test_run_suite_is_deterministic(suite):
    a = run_suite(suite)
    b = run_suite(suite)
    assert [r.model_dump(mode="json") for r in a.results] == [
        r.model_dump(mode="json") for r in b.results
    ]
    assert a.agreement_rate == b.agreement_rate
    assert a.per_spec == b.per_spec
    assert a.per_subgroup == b.per_subgroup


def test_protocol_hash_changes_when_a_scenario_file_changes(tmp_path):
    for name in ("scenarios.json", "scripted.json", "specs.json", "accept.json"):
        shutil.copy(EVALS_DIR / name, tmp_path / name)
    before = protocol_hash(tmp_path)
    assert before == protocol_hash(EVALS_DIR)

    scenarios = json.loads((tmp_path / "scenarios.json").read_text())
    scenarios[0]["expected_action"] = "block"
    (tmp_path / "scenarios.json").write_text(json.dumps(scenarios))
    after = protocol_hash(tmp_path)
    assert after != before
