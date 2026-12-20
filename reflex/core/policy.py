"""Policy: decides whether a proposed answer may be used (design doc S4, S6).

Backends propose answers; policy disposes. A policy is a fitted, immutable,
content-addressed artifact: it records how many labeled examples it was
fitted on (``support``), whether that support met the spec's floor
(``min_support_met``), and a hash of the fit set, so an acceptance decision
can be audited and replayed against exactly the policy that made it.

Acceptance rules (design doc S4/S6):
- Score specs: accept when the score meets ``accept_min_score`` (when set);
  with no threshold set, any (already validated) answer is accepted.
- Choice/boolean specs: accept when the answer is in ``accept_answers``
  (when set); with no list set, any valid answer is accepted.
- High-consequence specs: never accept unless the policy was explicitly
  fitted with ``min_support_met`` True — stronger evidence is required
  before a consequential decision may be automated (S6).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from reflex.core.hashing import content_hash
from reflex.core.spec import Action, ConsequenceClass, DecisionSpec, DecisionType


class Policy(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    version: str
    spec_id: str
    accept_min_score: float | None = None
    accept_answers: list[Any] | None = None
    action_on_accept: Action = Action.ALLOW
    support: int = Field(default=0, ge=0)
    min_support_met: bool = False
    fit_set_hash: str | None = None
    # v0.2 A1 certification provenance: the confidence level the policy's
    # risk claim was certified at, and the certified upper bound itself.
    # Both are None for policies that carry no bound-based certification
    # (e.g. hand-declared policies); a fitted policy that establishes a
    # guarantee always sets both.
    risk_confidence: float | None = None
    risk_bound: float | None = None

    _content_hash_cache: str | None = PrivateAttr(default=None)

    def content_hash(self) -> str:
        cached = self._content_hash_cache
        if cached is None:
            cached = content_hash(self.model_dump(mode="json"))
            self._content_hash_cache = cached
        return cached

    def model_copy(
        self, *, update: dict[str, Any] | None = None, deep: bool = False
    ) -> "Policy":
        copied = super().model_copy(update=update, deep=deep)
        if update:
            copied._content_hash_cache = None
        return copied

    def accepts(self, spec: DecisionSpec, answer: Any, score: float | None) -> bool:
        """Return True iff this policy accepts ``answer`` for ``spec``.

        ``answer`` is assumed to have already passed
        ``reflex.core.validation.validate_answer``; acceptance is a policy
        question, not a validity question.
        """
        # S6 stronger-evidence rule: high-consequence decisions require a
        # policy explicitly fitted with its support floor met.
        if spec.consequence_class == ConsequenceClass.HIGH and not self.min_support_met:
            return False

        if spec.type == DecisionType.SCORE:
            if self.accept_min_score is None:
                return True
            # The ``score`` argument (backend confidence) is the primary
            # quantity the threshold names; when a backend supplies no
            # score, fall back to the numeric answer itself.
            value = score if score is not None else answer
            try:
                return float(value) >= self.accept_min_score
            except (TypeError, ValueError):
                return False

        # Choice / boolean specs.
        if self.accept_answers is None:
            return True
        return answer in self.accept_answers
