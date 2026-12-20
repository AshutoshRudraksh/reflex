"""Cascade: the tiered execution path (design doc S3) and lifecycle (S4).

This is the ONLY execution path in Reflex (v0.2 A2). The API, the CLI,
the demo, and the eval reference runner all compose decisions through
this class; the stopgap mirrors that once shadowed it (``api/runner``,
the job-watcher evaluate loop, the eval reference implementation) are
gone.

Semantics (the reference table; tests/test_cascade_semantics.py checks
the implementation against an independent encoding of it):

- Tiers run cheapest-first in the order the spec declares; a missing
  backend is skipped without an attempt.
- Abstentions and invalid outputs escalate to the next tier.
- A valid answer carrying ``metadata["hard"]`` is terminal: accepted,
  action BLOCK, regardless of policy.
- A valid answer the policy accepts is terminal: accepted, action is
  the policy's ``action_on_accept`` — except that a CHOICE answer which
  itself names an action (``allow`` / ``ask`` / ``block``) IS the
  action. (This unifies the production cascade with the eval reference
  semantics for action-valued specs such as ``access.review``; the
  v0.1 divergence between the two is closed here.)
- A valid answer the policy REJECTS no longer terminates the cascade
  (v0.2 A2; v0.1 stopped at the first valid answer): the attempt is
  recorded with ``rejected=True``, the answer is remembered as the
  latest proposal, and the cascade escalates.
- With no policy (cold start, S4), the first valid answer is terminal:
  nothing is ever accepted, the proposal is recorded, action ASK.
- When tiers run out: if any proposal was made, the record carries the
  LAST proposal with accepted=False and action ASK; if none was, the
  spec's fallback governs (defer=ASK, fail_closed=BLOCK,
  fail_open=ALLOW with no answer — the documented P2 exception).
- In shadow mode everything is computed identically but the record's
  action is None — shadow never affects the application (FR-5). A
  shadow record therefore never carries an action, and an accepted
  shadow record always traces to a policy (or a hard terminal answer):
  the audit invariants in ``reflex.observability`` enforce both.
"""

from __future__ import annotations

from collections import OrderedDict
import math
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from reflex.core.backend import Backend
from reflex.core.hashing import content_hash
from reflex.core.policy import Policy
from reflex.core.records import DecisionRecord, TierAttempt
from reflex.core.spec import Action, DecisionSpec, DecisionType, Fallback, Mode
from reflex.core.validation import InvalidAnswer, validate_answer

_ACTION_NAMES = {a.value for a in Action}


class Cascade:
    def __init__(
        self,
        spec: DecisionSpec,
        policy: Policy | None,
        backends: dict[str, Backend],
        deadline_ms: int = 2000,
        audit_log: Any | None = None,
        max_idempotency_keys: int | None = None,
    ):
        if max_idempotency_keys is not None and max_idempotency_keys < 0:
            raise ValueError("max_idempotency_keys must be >= 0")
        self.spec = spec
        self.policy = policy
        self.backends = dict(backends)
        self.deadline_ms = deadline_ms
        # Optional reflex.observability.AuditLog: every fresh record this
        # cascade produces is emitted to it (idempotent cache hits are
        # not re-emitted). This is the single audit wiring for every
        # entry point that composes through Cascade.
        self.audit_log = audit_log
        self.max_idempotency_keys = max_idempotency_keys
        # (idempotency_key, tenant) -> record. A hit is served only
        # when the state also matches: the same key replayed with a
        # different state or by a different tenant is a conflict, not
        # a replay, and must never serve the first caller's record
        # (PR11 adversarial finding).
        self._by_idempotency_key: OrderedDict[tuple[str, str], DecisionRecord] = OrderedDict()

    def evaluate(
        self,
        state: dict[str, Any],
        tenant: str = "default",
        decision_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> DecisionRecord:
        state_hash: str | None = None
        if idempotency_key is not None:
            key = (idempotency_key, tenant)
            cached = self._by_idempotency_key.get(key)
            if cached is not None:
                state_hash = content_hash(state)
                if cached.state_hash == state_hash:
                    self._by_idempotency_key.move_to_end(key)
                    return cached

        spec = self.spec
        attempts: list[TierAttempt] = []
        feature_fields: set[str] = set()

        answer: Any = None
        accepted = False
        action: Action | None = None
        abstain_reason: str | None = None
        found_valid = False
        terminal = False

        eval_start = time.perf_counter()
        for tier in spec.tiers:
            backend = self.backends.get(tier)
            if backend is None:
                continue  # missing backend: skip, no attempt recorded

            elapsed_ms = (time.perf_counter() - eval_start) * 1000.0
            remaining_f = self.deadline_ms - elapsed_ms
            if self.deadline_ms > 0 and remaining_f <= 0.0:
                attempts.append(
                    TierAttempt(
                        attempt_id=str(uuid.uuid4()),
                        tier=tier,
                        backend_name=getattr(backend, "name", tier),
                        backend_version=getattr(backend, "version", "unknown"),
                        answer=None,
                        score=None,
                        abstained=True,
                        abstain_reason="deadline_exceeded",
                        latency_ms=0.0,
                        cost_estimate=0.0,
                    )
                )
                abstain_reason = "deadline_exceeded"
                break
            remaining_ms = (
                max(1, math.ceil(remaining_f))
                if self.deadline_ms > 0
                else self.deadline_ms
            )

            projected = spec.project_state(tier, state)
            feature_fields.update(projected.keys())

            result = backend.decide(spec, projected, remaining_ms)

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

            # A valid answer. Its disposition decides whether the
            # cascade stops here or escalates.
            found_valid = True
            is_hard = bool(result.metadata.get("hard"))

            if is_hard:
                # Terminal hard denial: accepted as a decision, action
                # BLOCK, regardless of policy (even with no policy).
                attempts.append(
                    TierAttempt(
                        attempt_id=str(uuid.uuid4()),
                        tier=tier,
                        backend_name=result.backend_name,
                        backend_version=result.backend_version,
                        answer=result.answer,
                        score=result.score,
                        abstained=False,
                        hard=True,
                        latency_ms=result.latency_ms,
                        cost_estimate=result.cost_estimate,
                    )
                )
                answer = result.answer
                accepted = True
                action = Action.BLOCK
                abstain_reason = None
                terminal = True
                break

            if self.policy is None:
                # Cold start (S4): no fitted policy, so nothing is ever
                # accepted. Terminal at the first valid answer: the
                # proposal is recorded and the application is asked.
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
                answer = result.answer
                accepted = False
                action = Action.ASK
                abstain_reason = "no fitted policy"
                terminal = True
                break

            if self.policy.accepts(spec, result.answer, result.score):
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
                answer = result.answer
                accepted = True
                action = self._action_on_accept(result.answer)
                abstain_reason = None
                terminal = True
                break

            # Valid but rejected by the policy (A2): record the attempt
            # as rejected, remember the proposal, and escalate. A later
            # tier may still produce an accepted (or hard) answer.
            attempts.append(
                TierAttempt(
                    attempt_id=str(uuid.uuid4()),
                    tier=tier,
                    backend_name=result.backend_name,
                    backend_version=result.backend_version,
                    answer=result.answer,
                    score=result.score,
                    abstained=False,
                    rejected=True,
                    latency_ms=result.latency_ms,
                    cost_estimate=result.cost_estimate,
                )
            )
            answer = result.answer  # latest proposal so far
            abstain_reason = "policy did not accept answer"
            continue

        if not terminal:
            accepted = False
            if found_valid:
                # Every valid answer was rejected: ask, carrying the
                # last proposal. The fallback does not apply — the
                # policy's rejections are themselves the disposition.
                action = Action.ASK
            else:
                answer = None
                if abstain_reason is None:
                    abstain_reason = "all tiers abstained"
                if spec.fallback == Fallback.FAIL_CLOSED:
                    action = Action.BLOCK
                elif spec.fallback == Fallback.FAIL_OPEN:
                    action = Action.ALLOW
                else:  # Fallback.DEFER
                    action = Action.ASK

        if spec.mode == Mode.SHADOW:
            # FR-5: shadow computes identically but never acts.
            # (== , not `is`: a spec built via model_copy can carry the
            # raw string "shadow", and an identity check would silently
            # let a shadow record act — Grok A2 audit latent bug.)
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
            state_hash=state_hash if state_hash is not None else content_hash(state),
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

        if idempotency_key is not None and self.max_idempotency_keys != 0:
            key = (idempotency_key, tenant)
            self._by_idempotency_key[key] = record
            self._by_idempotency_key.move_to_end(key)
            if self.max_idempotency_keys is not None:
                while len(self._by_idempotency_key) > self.max_idempotency_keys:
                    self._by_idempotency_key.popitem(last=False)
        if self.audit_log is not None:
            self.audit_log.emit(record)
        return record

    def _action_on_accept(self, answer: Any) -> Action:
        """Action for a policy-accepted answer.

        A CHOICE answer that itself names an action IS the action
        (action-valued specs such as access.review); anything else
        takes the policy's declared action_on_accept.
        """
        assert self.policy is not None
        if (
            self.spec.type == DecisionType.CHOICE
            and isinstance(answer, str)
            and answer in _ACTION_NAMES
        ):
            return Action(answer)
        return self.policy.action_on_accept
