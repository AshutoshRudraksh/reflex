"""DecisionSpec: the typed contract at the center of Reflex (design doc S1, S5).

A spec is immutable and content-addressed: ``content_hash`` covers every
field that affects execution, so a spec version can be pinned and replayed
(FR-8). Field permissions implement the privacy model (design doc S5/S6):
each tier sees only the state fields the spec declares for it.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator

from reflex.core.hashing import content_hash


class DecisionType(str, Enum):
    CHOICE = "choice"
    SCORE = "score"
    BOOLEAN = "boolean"


class Mode(str, Enum):
    SHADOW = "shadow"  # record only; never affect the application (FR-5)
    ACTIVE = "active"


class Fallback(str, Enum):
    DEFER = "defer"  # preferred default for ambiguous/consequential cases
    FAIL_OPEN = "fail_open"
    FAIL_CLOSED = "fail_closed"


class ConsequenceClass(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"  # requires human review or stronger evidence (design doc S6)


class Action(str, Enum):
    """What the application is authorized to do with an accepted answer."""

    ALLOW = "allow"
    ASK = "ask"  # escalate to a human
    BLOCK = "block"


class DecisionSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    version: str
    type: DecisionType
    options: list[str] | None = None  # required for CHOICE
    range: tuple[float, float] | None = None  # required for SCORE
    state_schema: str = "state-v1"
    risk_target: float = Field(default=0.05, ge=0.0, le=1.0)
    # Confidence level (1 - delta) for bound-based risk certification
    # (v0.2 A1): a fitted policy may claim the risk target only when the
    # one-sided Clopper-Pearson upper bound at this confidence is within
    # the target. delta = 1 - risk_confidence.
    risk_confidence: float = Field(default=0.95, gt=0.5, lt=1.0)
    mode: Mode = Mode.SHADOW
    fallback: Fallback = Fallback.DEFER
    tiers: list[str] = Field(default_factory=lambda: ["rules"])
    consequence_class: ConsequenceClass = ConsequenceClass.LOW
    min_support: int = Field(default=30, ge=0)  # labeled-support floor (S4)
    # tier name -> state fields that tier may see; absent tier = all fields
    field_permissions: dict[str, list[str]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_shape(self) -> "DecisionSpec":
        if self.type == DecisionType.CHOICE and not self.options:
            raise ValueError("choice specs require a non-empty options list")
        if self.type == DecisionType.SCORE:
            if self.range is None or not (self.range[0] < self.range[1]):
                raise ValueError("score specs require range=(min, max) with min < max")
        if not self.tiers:
            raise ValueError("spec must declare at least one tier")
        if len(set(self.tiers)) != len(self.tiers):
            # A duplicated tier makes the cascade invoke the same
            # backend twice and "escalate" a rejection to itself
            # (PR11 adversarial finding); the contract forbids it.
            raise ValueError("spec tiers must not contain duplicates")
        return self

    _content_hash_cache: str | None = PrivateAttr(default=None)
    _field_perm_sets: dict[str, frozenset[str]] | None = PrivateAttr(default=None)

    def content_hash(self) -> str:
        cached = self._content_hash_cache
        if cached is None:
            cached = content_hash(self.model_dump(mode="json"))
            self._content_hash_cache = cached
        return cached

    def model_copy(
        self, *, update: dict[str, Any] | None = None, deep: bool = False
    ) -> "DecisionSpec":
        copied = super().model_copy(update=update, deep=deep)
        if update:
            copied._content_hash_cache = None
            copied._field_perm_sets = None
        return copied

    def project_state(self, tier: str, state: dict[str, Any]) -> dict[str, Any]:
        """Minimize state for a tier per the spec's field permissions (S6)."""
        perm_sets = self._field_perm_sets
        if perm_sets is None:
            perm_sets = {t: frozenset(fs) for t, fs in self.field_permissions.items()}
            self._field_perm_sets = perm_sets
        allowed = perm_sets.get(tier)
        if allowed is None:
            return dict(state)
        return {k: v for k, v in state.items() if k in allowed}
