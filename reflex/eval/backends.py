"""Deterministic backends for the eval harness (design doc S7).

``ScriptedBackend`` is an oracle stand-in: it answers from a fixed lookup
table keyed on a designated state field, so a golden scenario's outcome is
fully determined by the frozen suite files. It measures contract/cascade
correctness, never model quality (see evals/PROTOCOL.md).
"""

from __future__ import annotations

from typing import Any

from reflex.core.backend import BackendResult
from reflex.core.spec import DecisionSpec

# A table entry is either (answer, score) or ("abstain", reason).
ScriptedEntry = tuple[Any, Any] | list[Any]


class ScriptedBackend:
    name = "scripted"
    version = "1.0.0"
    tier = "scripted"

    def __init__(
        self,
        table: dict[str, ScriptedEntry],
        key: str = "case",
    ):
        self._table = dict(table)
        self._key = key

    def decide(
        self, spec: DecisionSpec, state: dict[str, Any], deadline_ms: int
    ) -> BackendResult:
        case = state.get(self._key)
        entry = self._table.get(case) if isinstance(case, str) else None
        if entry is None:
            return BackendResult(
                backend_name=self.name,
                backend_version=self.version,
                abstained=True,
                abstain_reason="unscripted case",
                latency_ms=0.0,
                cost_estimate=0.0,
            )
        first, second = entry[0], entry[1] if len(entry) > 1 else None
        if first == "abstain":
            return BackendResult(
                backend_name=self.name,
                backend_version=self.version,
                abstained=True,
                abstain_reason=str(second),
                latency_ms=0.0,
                cost_estimate=0.0,
                metadata={"case": case},
            )
        return BackendResult(
            backend_name=self.name,
            backend_version=self.version,
            answer=first,
            score=second,
            latency_ms=0.0,
            cost_estimate=0.0,
            metadata={"case": case},
        )
