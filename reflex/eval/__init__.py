"""Reflex eval harness: frozen golden scenarios, hashed protocol,
repeated deterministic runs (design doc S7)."""

from reflex.eval.backends import ScriptedBackend
from reflex.eval.harness import (
    EvalReport,
    Scenario,
    ScenarioResult,
    SelectiveStats,
    Suite,
    load_suite,
    protocol_hash,
    run_suite,
)
from reflex.eval.runner import RunnerResult, run_case

__all__ = [
    "EvalReport",
    "RunnerResult",
    "Scenario",
    "ScenarioResult",
    "ScriptedBackend",
    "SelectiveStats",
    "Suite",
    "load_suite",
    "protocol_hash",
    "run_case",
    "run_suite",
]
