"""Reference cascade runner for the eval harness (design doc S3, S7).

IMPORTANT: ``reflex.core.cascade`` / ``reflex.core.policy`` are built in a
parallel PR and are absent from this branch. This runner is the REFERENCE
IMPLEMENTATION of the S3 path over the PR1 contracts; the core cascade must
match its observable behaviour on the frozen golden suite:

1. Tiers run in the order the spec declares them.
2. An abstention moves to the next tier; it is never an answer.
3. Each proposed answer is checked with ``validate_answer``; an invalid
   answer is discarded and the cascade moves to the next tier.
4. The cascade stops at the first valid answer.
5. A result carrying ``metadata["hard"]`` is terminal: the action is BLOCK.
6. Otherwise acceptance comes from the per-spec accept config:
   ``accept_min_score`` (score >= threshold) for score specs, or
   ``accept_answers`` (answer in the list) for choice/boolean specs.
7. Action mapping: hard -> block; accepted -> allow (a choice answer that
   is itself an action name maps to that action; boolean True -> allow);
   anything else (not accepted, or no tier produced a valid answer) -> ask,
   the DEFER fallback.

Deterministic by construction: no clocks feed any comparison; latencies on
attempts are recorded but excluded from outcome equality.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from reflex.core.backend import Backend
from reflex.core.records import TierAttempt
from reflex.core.spec import Action, DecisionSpec
from reflex.core.validation import InvalidAnswer, validate_answer

DEADLINE_MS = 1000


class RunnerResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    answer: Any = None
    action: Action
    accepted: bool = False
    hard: bool = False
    attempts: list[TierAttempt] = []


def _accepted(spec_accept: dict[str, Any], answer: Any, score: float | None) -> bool:
    if "accept_min_score" in spec_accept:
        return score is not None and score >= float(spec_accept["accept_min_score"])
    if "accept_answers" in spec_accept:
        return answer in spec_accept["accept_answers"]
    return False


def _action_for_accepted(answer: Any) -> Action:
    if isinstance(answer, str) and answer in {a.value for a in Action}:
        return Action(answer)
    return Action.ALLOW


def run_case(
    spec: DecisionSpec,
    state: dict[str, Any],
    backends: dict[str, Backend],
    accept_config: dict[str, Any],
) -> RunnerResult:
    """Run one state through the reference cascade for ``spec``."""
    spec_accept = accept_config.get(spec.id, {})
    attempts: list[TierAttempt] = []
    for idx, tier in enumerate(spec.tiers):
        backend = backends.get(tier)
        if backend is None:
            continue
        result = backend.decide(spec, spec.project_state(tier, state), DEADLINE_MS)
        attempt = TierAttempt(
            attempt_id=f"{tier}-{idx}",
            tier=tier,
            backend_name=result.backend_name,
            backend_version=result.backend_version,
            answer=result.answer,
            score=result.score,
            abstained=result.abstained,
            abstain_reason=result.abstain_reason,
            latency_ms=result.latency_ms,
            cost_estimate=result.cost_estimate,
        )
        if result.abstained:
            attempts.append(attempt)
            continue
        try:
            validate_answer(spec, result.answer)
        except InvalidAnswer as exc:
            attempts.append(
                attempt.model_copy(
                    update={"invalid": True, "invalid_reason": str(exc)}
                )
            )
            continue
        attempts.append(attempt)
        if result.metadata.get("hard"):
            return RunnerResult(
                answer=result.answer,
                action=Action.BLOCK,
                accepted=True,
                hard=True,
                attempts=attempts,
            )
        if _accepted(spec_accept, result.answer, result.score):
            return RunnerResult(
                answer=result.answer,
                action=_action_for_accepted(result.answer),
                accepted=True,
                attempts=attempts,
            )
        return RunnerResult(
            answer=result.answer,
            action=Action.ASK,
            accepted=False,
            attempts=attempts,
        )
    return RunnerResult(answer=None, action=Action.ASK, attempts=attempts)
