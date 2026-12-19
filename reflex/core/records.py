"""DecisionRecord and Outcome: the immutable audit trail (design doc S5).

Every execution writes exactly one record linking spec hash, policy hash,
tier attempts, result, and (later) its outcome. Records are append-only.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from reflex.core.hashing import content_hash
from reflex.core.spec import Action, Mode


class TierAttempt(BaseModel):
    model_config = ConfigDict(frozen=True)

    attempt_id: str
    tier: str
    backend_name: str
    backend_version: str
    answer: Any = None
    score: float | None = None
    abstained: bool = False
    abstain_reason: str | None = None
    invalid: bool = False  # backend output failed validation (S3 step 5)
    invalid_reason: str | None = None
    # v0.2 A2: disposition of a valid answer, recorded on the attempt so
    # the audit can reconstruct why the cascade moved on or stopped.
    hard: bool = False  # terminal hard denial (metadata["hard"])
    rejected: bool = False  # valid answer the policy did not accept
    latency_ms: float = 0.0
    cost_estimate: float = 0.0


class DecisionRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    decision_id: str
    tenant: str = "default"
    timestamp: str  # ISO-8601 UTC
    spec_id: str
    spec_version: str
    spec_hash: str
    policy_id: str | None = None
    policy_version: str | None = None
    policy_hash: str | None = None
    state_hash: str
    feature_manifest: list[str]  # state fields any tier was permitted to see
    attempts: list[TierAttempt]
    answer: Any = None
    accepted: bool = False
    action: Action | None = None
    risk_estimate: float | None = None
    abstain_reason: str | None = None
    mode: Mode = Mode.SHADOW
    total_latency_ms: float = 0.0
    total_cost: float = 0.0

    def content_hash(self) -> str:
        return content_hash(self.model_dump(mode="json"))


class Outcome(BaseModel):
    model_config = ConfigDict(frozen=True)

    outcome_id: str
    decision_id: str
    label: Any  # the observed answer, in the spec's answer type
    utility: float | None = None
    source: str
    observed_at: str  # ISO-8601 UTC
