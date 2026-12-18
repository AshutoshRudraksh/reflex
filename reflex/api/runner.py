"""Stopgap local evaluation runner (superseded by the cascade PR).

This module is a temporary stand-in for ``reflex.core.cascade``, which is
being built in a parallel PR and does not exist in this worktree. It exists
so the storage/API/CLI PR has something concrete to compose evaluation
through without importing ``reflex.core.policy`` or ``reflex.core.cascade``
at module load (or at all).

Semantics (deliberately simple; the cascade PR supersedes them):

- Tiers run in ``spec.tiers`` order. ``backends`` is keyed by tier name
  (a backend whose ``tier`` attribute matches is also accepted).
- Each backend sees only ``spec.project_state(tier, state)``.
- Answers are validated with ``reflex.core.validation.validate_answer``;
  invalid answers are recorded as invalid attempts and never accepted.
- Evaluation stops at the first valid answer, or at a hard result
  (``metadata["hard"] is True``, e.g. a hard rules denial).
- ``accepted`` is True iff a valid answer was found.
- ``action``: ``BLOCK`` if the accepted answer came from a hard result,
  ``ALLOW`` if an answer was accepted, ``ASK`` if none was; in shadow
  mode ``action`` is always ``None`` (FR-5: shadow never acts).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from reflex.core.backend import Backend
from reflex.core.hashing import content_hash
from reflex.core.records import DecisionRecord, TierAttempt
from reflex.core.spec import Action, DecisionSpec, Mode
from reflex.core.validation import InvalidAnswer, validate_answer


def _backend_for(backends: dict[str, Backend], tier: str) -> Backend | None:
    if tier in backends:
        return backends[tier]
    for backend in backends.values():
        if getattr(backend, "tier", None) == tier:
            return backend
    return None


def run_decision(
    spec: DecisionSpec,
    backends: dict[str, Backend],
    state: dict[str, Any],
    *,
    tenant: str = "default",
    decision_id: str | None = None,
    deadline_ms: int = 1000,
) -> DecisionRecord:
    """Run ``spec``'s tiers over ``state`` and build a DecisionRecord."""
    decision_id = decision_id or uuid.uuid4().hex
    attempts: list[TierAttempt] = []
    feature_manifest: list[str] = []
    answer: Any = None
    accepted = False
    hard = False
    last_abstain_reason: str | None = None

    for tier in spec.tiers:
        backend = _backend_for(backends, tier)
        if backend is None:
            continue
        projected = spec.project_state(tier, state)
        for field in projected:
            if field not in feature_manifest:
                feature_manifest.append(field)
        result = backend.decide(spec, projected, deadline_ms)
        is_hard = bool(result.metadata.get("hard")) if result.metadata else False

        invalid = False
        invalid_reason: str | None = None
        if not result.abstained and result.answer is not None:
            try:
                validate_answer(spec, result.answer)
            except InvalidAnswer as exc:
                invalid = True
                invalid_reason = str(exc)

        attempts.append(
            TierAttempt(
                attempt_id=f"{decision_id}:{tier}:{len(attempts)}",
                tier=tier,
                backend_name=result.backend_name,
                backend_version=result.backend_version,
                answer=result.answer,
                score=result.score,
                abstained=result.abstained,
                abstain_reason=result.abstain_reason,
                invalid=invalid,
                invalid_reason=invalid_reason,
                latency_ms=result.latency_ms,
                cost_estimate=result.cost_estimate,
            )
        )

        if result.abstained:
            last_abstain_reason = result.abstain_reason
            continue
        if invalid:
            last_abstain_reason = invalid_reason
            if is_hard:
                break
            continue

        # First valid answer wins; a hard result is terminal by definition.
        answer = result.answer
        accepted = True
        hard = is_hard
        break

    if spec.mode is Mode.SHADOW:
        action: Action | None = None
    elif accepted and hard:
        action = Action.BLOCK
    elif accepted:
        action = Action.ALLOW
    else:
        action = Action.ASK

    return DecisionRecord(
        decision_id=decision_id,
        tenant=tenant or "default",
        timestamp=datetime.now(timezone.utc).isoformat(),
        spec_id=spec.id,
        spec_version=spec.version,
        spec_hash=spec.content_hash(),
        state_hash=content_hash(state),
        feature_manifest=feature_manifest,
        attempts=attempts,
        answer=answer,
        accepted=accepted,
        action=action,
        abstain_reason=None if accepted else (last_abstain_reason or "no backend produced a valid answer"),
        mode=spec.mode,
        total_latency_ms=sum(a.latency_ms for a in attempts),
        total_cost=sum(a.cost_estimate for a in attempts),
    )
