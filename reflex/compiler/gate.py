"""The compilation promotion gate (design doc S4).

A local head may be promoted only when, on a FROZEN evaluation set, it
matches the labels at the required agreement, its selective risk at the
operating threshold stays within the risk target, and it has a
rollback-ready predecessor (checked by the caller via the registry).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from reflex.compiler.head import LocalHead


class GateReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    passed: bool
    agreement: float
    coverage: float
    selective_risk: float
    support: int
    reasons: list[str]


def promotion_gate(
    head: LocalHead,
    frozen: list[tuple[dict[str, Any], bool]],
    threshold: float,
    risk_target: float,
    min_agreement: float = 0.9,
) -> GateReport:
    if not frozen:
        raise ValueError("promotion gate requires a non-empty frozen set")
    agree = accepted = errors = 0
    for state, positive in frozen:
        s = head.score(state)
        if (s >= 0.5) == positive:
            agree += 1
        if s >= threshold:
            accepted += 1
            if not positive:
                errors += 1
    agreement = agree / len(frozen)
    coverage = accepted / len(frozen)
    risk = errors / accepted if accepted else 0.0
    reasons = []
    if agreement < min_agreement:
        reasons.append(f"agreement {agreement:.3f} < required {min_agreement}")
    if risk > risk_target:
        reasons.append(f"selective risk {risk:.3f} > risk target {risk_target}")
    if accepted == 0:
        reasons.append("head accepts nothing at the operating threshold")
    return GateReport(passed=not reasons, agreement=agreement, coverage=coverage,
                      selective_risk=risk, support=len(frozen), reasons=reasons)
