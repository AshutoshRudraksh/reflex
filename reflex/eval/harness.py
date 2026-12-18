"""Eval harness: load the frozen golden suite and score the reference
runner against it (design doc S7).

Agreement here measures contract/cascade correctness against a scripted
oracle — NOT model quality. See evals/PROTOCOL.md for the freeze rule and
the benchmark-checklist caveats.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from reflex.adapters.rules import RulesBackend
from reflex.core.spec import Action, DecisionSpec
from reflex.eval.backends import ScriptedBackend
from reflex.eval.runner import run_case

PROTOCOL_FILES = ["scenarios.json", "scripted.json", "specs.json", "accept.json"]
SELECTIVE_SPEC = "job.relevance"


class Scenario(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    spec_id: str
    state: dict[str, Any]
    expected_answer: Any = None
    expected_action: Action
    subgroup: str
    notes: str = ""


class Suite(BaseModel):
    model_config = ConfigDict(frozen=True)

    specs: dict[str, DecisionSpec]
    rules: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    scenarios: list[Scenario]
    scripted: dict[str, dict[str, list[Any]]]
    accept: dict[str, dict[str, Any]]


class ScenarioResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    spec_id: str
    got_answer: Any = None
    got_action: str
    answer_match: bool | None
    action_match: bool
    passed: bool


class SelectiveStats(BaseModel):
    model_config = ConfigDict(frozen=True)

    total: int
    allows: int
    coverage: float  # share of scenarios whose got_action is allow
    selective_risk: float  # among allows, share whose expected_action != allow


class EvalReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    results: list[ScenarioResult]
    total: int
    passed: int
    agreement_rate: float
    per_spec: dict[str, float]
    per_subgroup: dict[str, float]
    selective: SelectiveStats


def protocol_hash(evals_dir: Path) -> str:
    """SHA-256 over the frozen protocol files, in PROTOCOL_FILES order."""
    digest = hashlib.sha256()
    for name in PROTOCOL_FILES:
        digest.update(name.encode("utf-8"))
        digest.update(b"\0")
        digest.update((Path(evals_dir) / name).read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def load_suite(evals_dir: Path) -> Suite:
    evals_dir = Path(evals_dir)
    specs_doc = json.loads((evals_dir / "specs.json").read_text())
    specs = {
        s["id"]: DecisionSpec.model_validate(s) for s in specs_doc["specs"]
    }
    scenarios = [
        Scenario.model_validate(s)
        for s in json.loads((evals_dir / "scenarios.json").read_text())
    ]
    scripted = json.loads((evals_dir / "scripted.json").read_text())
    accept = json.loads((evals_dir / "accept.json").read_text())
    return Suite(
        specs=specs,
        rules=specs_doc.get("rules", {}),
        scenarios=scenarios,
        scripted=scripted,
        accept=accept,
    )


def _backends_for(suite: Suite, spec_id: str) -> dict[str, Any]:
    backends: dict[str, Any] = {}
    if suite.rules.get(spec_id):
        backends["rules"] = RulesBackend(suite.rules[spec_id])
    if suite.scripted.get(spec_id) is not None:
        backends["scripted"] = ScriptedBackend(suite.scripted[spec_id])
    return backends


def _agreement(results: list[ScenarioResult]) -> float:
    if not results:
        return 0.0
    return sum(1 for r in results if r.passed) / len(results)


def run_suite(suite: Suite) -> EvalReport:
    results: list[ScenarioResult] = []
    backends_by_spec = {sid: _backends_for(suite, sid) for sid in suite.specs}
    for scenario in suite.scenarios:
        spec = suite.specs[scenario.spec_id]
        outcome = run_case(
            spec, scenario.state, backends_by_spec[scenario.spec_id], suite.accept
        )
        answer_match = (
            None
            if scenario.expected_answer is None
            else outcome.answer == scenario.expected_answer
        )
        action_match = outcome.action == scenario.expected_action
        results.append(
            ScenarioResult(
                id=scenario.id,
                spec_id=scenario.spec_id,
                got_answer=outcome.answer,
                got_action=outcome.action.value,
                answer_match=answer_match,
                action_match=action_match,
                passed=action_match and (answer_match is not False),
            )
        )
    per_spec = {
        sid: _agreement([r for r in results if r.spec_id == sid])
        for sid in sorted({r.spec_id for r in results})
    }
    per_subgroup = {
        sg: _agreement(
            [r for r, s in zip(results, suite.scenarios) if s.subgroup == sg]
        )
        for sg in sorted({s.subgroup for s in suite.scenarios})
    }
    sel_scenarios = [s for s in suite.scenarios if s.spec_id == SELECTIVE_SPEC]
    sel_results = [r for r in results if r.spec_id == SELECTIVE_SPEC]
    allows = [r for r in sel_results if r.got_action == Action.ALLOW.value]
    bad_allows = sum(
        1
        for r, s in zip(sel_results, sel_scenarios)
        if r.got_action == Action.ALLOW.value
        and s.expected_action != Action.ALLOW
    )
    selective = SelectiveStats(
        total=len(sel_results),
        allows=len(allows),
        coverage=(len(allows) / len(sel_results)) if sel_results else 0.0,
        selective_risk=(bad_allows / len(allows)) if allows else 0.0,
    )
    passed = sum(1 for r in results if r.passed)
    return EvalReport(
        results=results,
        total=len(results),
        passed=passed,
        agreement_rate=(passed / len(results)) if results else 0.0,
        per_spec=per_spec,
        per_subgroup=per_subgroup,
        selective=selective,
    )
