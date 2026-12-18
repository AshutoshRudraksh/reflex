"""Cascade: the tiered execution path (design doc S3) and lifecycle (S4).

Tiers run cheapest-first in the order the spec declares. The cascade stops
at the first valid answer: acceptance of that answer is a policy question
(``reflex.core.policy``), never a backend question. Abstentions and invalid
outputs escalate to the next tier. When no tier yields a valid answer, the
spec's fallback governs. In shadow mode everything is computed identically
but the record's action is None — shadow never affects the application
(FR-5, design doc S4 cold-start rule).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from reflex.core.backend import Backend
from reflex.core.hashing import content_hash
from reflex.core.policy import Policy
from reflex.core.records import DecisionRecord, TierAttempt
from reflex.core.spec import Action, DecisionSpec, Fallback, Mode
from reflex.core.validation import InvalidAnswer, validate_answer


class Cascade:
    def __init__(
        self,
        spec: DecisionSpec,
        policy: Policy | None,
        backends: dict[str, Backend],
        deadline_ms: int = 2000,
    ):
        self.spec = spec
        self.policy = policy
        self.backends = dict(backends)
        self.deadline_ms = deadline_ms
        self._by_idempotency_key: dict[str, DecisionRecord] = {}

    def evaluate(
        self,
        state: dict[str, Any],
        tenant: str = "default",
        decision_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> DecisionRecord:
        if idempotency_key is not None and idempotency_key in self._by_idempotency_key:
            return self._by_idempotency_key[idempotency_key]

        spec = self.spec
        attempts: list[TierAttempt] = []
        feature_fields: set[str] = set()

        answer: Any = None
        accepted = False
        action: Action | None = None
        abstain_reason: str | None = None
        found_valid = False

        for tier in spec.tiers:
            backend = self.backends.get(tier)
            if backend is None:
                continue  # missing backend: skip, no attempt recorded

            projected = spec.project_state(tier, state)
            feature_fields.update(projected.keys())

            result = backend.decide(spec, projected, self.deadline_ms)

            if result.abstained:
                attempts.append(
                    TierAttempt(
                        attempt_id=str(uuid.uuid4()),
                        tier=tier,
                        backend_name=result.backend_name,
                        backend_version=result.backend_version,
                        answer=None,
                        score=result.score,
                        abstained=True,
                        abstain_reason=result.abstain_reason,
                        latency_ms=result.latency_ms,
                        cost_estimate=result.cost_estimate,
                    )
                )
                abstain_reason = result.abstain_reason
                continue

            # Non-abstaining: validate at the boundary (S3 step 4/5).
            try:
                validate_answer(spec, result.answer)
            except InvalidAnswer as exc:
                attempts.append(
                    TierAttempt(
                        attempt_id=str(uuid.uuid4()),
                        tier=tier,
                        backend_name=result.backend_name,
                        backend_version=result.backend_version,
                        answer=result.answer,
                        score=result.score,
                        abstained=False,
                        invalid=True,
                        invalid_reason=str(exc),
                        latency_ms=result.latency_ms,
                        cost_estimate=result.cost_estimate,
                    )
                )
                abstain_reason = str(exc)
                continue

            # First valid answer: record the attempt and stop, whatever
            # the acceptance decision is.
            attempts.append(
                TierAttempt(
                    attempt_id=str(uuid.uuid4()),
                    tier=tier,
                    backend_name=result.backend_name,
                    backend_version=result.backend_version,
                    answer=result.answer,
                    score=result.score,
                    abstained=False,
                    latency_ms=result.latency_ms,
                    cost_estimate=result.cost_estimate,
                )
            )
            found_valid = True
            answer = result.answer

            if result.metadata.get("hard"):
                # Terminal hard denial: accepted as a decision, action BLOCK,
                # regardless of policy (even with no policy at all).
                accepted = True
                action = Action.BLOCK
                abstain_reason = None
            elif self.policy is not None and self.policy.accepts(
                spec, result.answer, result.score
            ):
                accepted = True
                action = self.policy.action_on_accept
                abstain_reason = None
            elif self.policy is None:
                # Cold start (S4): no fitted policy, so nothing is ever
                # accepted. The proposed answer is recorded for shadow /
                # descriptive use and the application is asked.
                accepted = False
                action = Action.ASK
                abstain_reason = "no fitted policy"
            else:
                accepted = False
                action = Action.ASK
                abstain_reason = "policy did not accept answer"
            break

        if not found_valid:
            answer = None
            accepted = False
            if abstain_reason is None:
                abstain_reason = "all tiers abstained"
            if spec.fallback is Fallback.FAIL_CLOSED:
                action = Action.BLOCK
            elif spec.fallback is Fallback.FAIL_OPEN:
                action = Action.ALLOW
            else:  # Fallback.DEFER
                action = Action.ASK

        if spec.mode is Mode.SHADOW:
            # FR-5: shadow computes identically but never acts.
            action = None

        record = DecisionRecord(
            decision_id=decision_id or str(uuid.uuid4()),
            tenant=tenant,
            timestamp=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            spec_id=spec.id,
            spec_version=spec.version,
            spec_hash=spec.content_hash(),
            policy_id=self.policy.id if self.policy is not None else None,
            policy_version=self.policy.version if self.policy is not None else None,
            policy_hash=self.policy.content_hash() if self.policy is not None else None,
            state_hash=content_hash(state),
            feature_manifest=sorted(feature_fields),
            attempts=attempts,
            answer=answer,
            accepted=accepted,
            action=action,
            risk_estimate=None,  # calibration supplies this in PR5
            abstain_reason=abstain_reason,
            mode=spec.mode,
            total_latency_ms=sum(a.latency_ms for a in attempts),
            total_cost=sum(a.cost_estimate for a in attempts),
        )

        if idempotency_key is not None:
            self._by_idempotency_key[idempotency_key] = record
        return record
