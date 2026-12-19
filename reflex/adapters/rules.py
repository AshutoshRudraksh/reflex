"""T0 rules adapter: deterministic hard constraints (design doc S3).

Rules run first when they can decide safely. A matching rule returns its
declared answer immediately; no match is an abstention, never a guess.
A rule whose answer is a hard denial carries metadata {"hard": true} so
the cascade can treat it as a terminal BLOCK.
"""

from __future__ import annotations

import time
from typing import Any

from reflex.core.backend import BackendResult
from reflex.core.spec import DecisionSpec

_OPS = {
    "eq": lambda a, b: a == b,
    "neq": lambda a, b: a != b,
    "in": lambda a, b: a in b,
    "not_in": lambda a, b: a not in b,
    "gte": lambda a, b: a is not None and a >= b,
    "lte": lambda a, b: a is not None and a <= b,
    "gt": lambda a, b: a is not None and a > b,
    "lt": lambda a, b: a is not None and a < b,
    "contains": lambda a, b: a is not None and b in a,
    "exists": lambda a, b: a is not None,
}


class RulesBackend:
    name = "rules"
    version = "1.0.0"
    tier = "rules"

    def __init__(self, rules: list[dict[str, Any]]):
        for r in rules:
            if r.get("op") not in _OPS:
                raise ValueError(f"unknown rule op {r.get('op')!r}")
            if "field" not in r or "answer" not in r:
                raise ValueError("each rule requires 'field' and 'answer'")
        self._rules = rules

    def decide(
        self, spec: DecisionSpec, state: dict[str, Any], deadline_ms: int
    ) -> BackendResult:
        start = time.perf_counter()
        for rule in self._rules:
            actual = state.get(rule["field"])
            if _OPS[rule["op"]](actual, rule.get("value")):
                return BackendResult(
                    backend_name=self.name,
                    backend_version=self.version,
                    answer=rule["answer"],
                    score=rule.get("score", 1.0),
                    latency_ms=(time.perf_counter() - start) * 1000.0,
                    cost_estimate=0.0,
                    metadata={
                        "rule": rule.get("name", rule["field"]),
                        "hard": bool(rule.get("hard", False)),
                        "reason": rule.get("reason", "rule matched"),
                    },
                )
        return BackendResult(
            backend_name=self.name,
            backend_version=self.version,
            abstained=True,
            abstain_reason="no rule matched",
            latency_ms=(time.perf_counter() - start) * 1000.0,
            cost_estimate=0.0,
        )
