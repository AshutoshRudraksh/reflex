"""Calibration / policy fitting (design doc S4 calibrate, S7 evaluation).

Pure-Python statistics only (stdlib + pydantic): no numpy / sklearn.

Encoding for "accepts nothing"
------------------------------
When no threshold qualifies, a policy must still be a valid Policy-shaped
dict. ``accept_min_score=None`` is *not* used (it would be ambiguous with
"no threshold fitted yet"). Instead ``accept_min_score`` is set to ``2.0``,
above any legal score (scores live in ``[0, 1]`` for score decisions, and
the spec range is checked by callers), with ``accept_answers=[]`` and
``guarantee_established=False`` on the :class:`FitResult`. No example with
a legal score can satisfy ``score >= 2.0``, so the policy accepts nothing.
"""

from __future__ import annotations

import math

from pydantic import BaseModel, ConfigDict, Field

from reflex.core.hashing import content_hash
from reflex.core.spec import DecisionSpec

#: Sentinel threshold above any legal score: policy accepts nothing.
ACCEPT_NOTHING_THRESHOLD = 2.0


class LabeledExample(BaseModel):
    model_config = ConfigDict(frozen=True)

    score: float
    correct: bool
    subgroup: str | None = None


class CurvePoint(BaseModel):
    model_config = ConfigDict(frozen=True)

    threshold: float
    coverage: float
    selective_risk: float
    support: int  # accepted count


class FitResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    policy: dict
    curve: list[CurvePoint]
    chosen_threshold: float | None
    support: int
    guarantee_established: bool


def risk_coverage_curve(examples: list[LabeledExample]) -> list[CurvePoint]:
    """Risk-coverage curve over candidate thresholds.

    Candidates are the sorted unique scores, descending, plus ``+inf``
    (accept none, listed first as it is the largest threshold). For a
    threshold ``t``: accepted = examples with ``score >= t``;
    ``coverage = accepted / total``; ``selective_risk`` is the fraction
    incorrect among accepted (0.0 when none are accepted).
    """
    total = len(examples)
    thresholds: list[float] = [math.inf] + sorted({e.score for e in examples}, reverse=True)
    points: list[CurvePoint] = []
    for t in thresholds:
        accepted = [e for e in examples if e.score >= t]
        support = len(accepted)
        coverage = (support / total) if total else 0.0
        incorrect = sum(1 for e in accepted if not e.correct)
        selective_risk = (incorrect / support) if support else 0.0
        points.append(
            CurvePoint(
                threshold=t,
                coverage=coverage,
                selective_risk=selective_risk,
                support=support,
            )
        )
    return points


def _fit_set_hash(examples: list[LabeledExample]) -> str:
    tuples = sorted((e.score, e.correct, e.subgroup) for e in examples)
    # JSON-canonical form: tuples -> lists, None preserved.
    payload = [[s, c, g] for (s, c, g) in tuples]
    return content_hash(payload)


def fit_policy(
    spec: DecisionSpec,
    examples: list[LabeledExample],
    policy_id: str,
    version: str,
) -> FitResult:
    """Fit a Policy-shaped dict for ``spec`` from labeled examples.

    Chooses the threshold with the largest coverage whose selective risk
    is ``<= spec.risk_target`` and whose accepted support is
    ``>= spec.min_support``. Deterministic: the curve and the sorted-tuple
    hash depend only on the multiset of examples, not their order.
    """
    curve = risk_coverage_curve(examples)
    fit_hash = _fit_set_hash(examples)

    qualifying = [
        p
        for p in curve
        if p.selective_risk <= spec.risk_target and p.support >= spec.min_support
    ]
    # Largest coverage wins; on a tie the lowest threshold (same coverage,
    # more permissive on future scores between the two) — but coverage is
    # strictly determined by threshold ordering, so ties only occur for
    # the +inf / empty case. Sorting is deterministic regardless.
    chosen: CurvePoint | None = None
    if qualifying:
        chosen = max(qualifying, key=lambda p: (p.coverage, -p.threshold if math.isfinite(p.threshold) else 0.0))
        # max() with coverage tie: prefer finite threshold; +inf has coverage 0
        # and support 0, so it can only qualify when min_support == 0, in which
        # case any finite qualifying point has coverage >= 0. Prefer finite.
        finite_qualifying = [p for p in qualifying if math.isfinite(p.threshold)]
        if finite_qualifying:
            best_cov = max(p.coverage for p in finite_qualifying)
            chosen = min(
                (p for p in finite_qualifying if p.coverage == best_cov),
                key=lambda p: p.threshold,
            )
        else:
            chosen = qualifying[0]

    guarantee = chosen is not None
    if guarantee:
        assert chosen is not None
        accept_min_score: float = chosen.threshold
        accept_answers = None
        support = chosen.support
        chosen_threshold: float | None = chosen.threshold
    else:
        accept_min_score = ACCEPT_NOTHING_THRESHOLD
        accept_answers = []
        support = 0
        chosen_threshold = None

    policy: dict = {
        "id": policy_id,
        "version": version,
        "spec_id": spec.id,
        "accept_min_score": accept_min_score,
        "accept_answers": accept_answers,
        "action_on_accept": "allow",
        "support": support,
        "min_support_met": bool(support >= spec.min_support and guarantee),
        "fit_set_hash": fit_hash,
    }
    return FitResult(
        policy=policy,
        curve=curve,
        chosen_threshold=chosen_threshold,
        support=support,
        guarantee_established=guarantee,
    )


def calibration_metrics(examples: list[LabeledExample]) -> dict:
    """Brier score and Expected Calibration Error (10 equal-width bins).

    ``score`` is treated as the predicted probability that the answer is
    correct; the label is ``correct``. Pure Python.

    Returns a dict with both short and long key names for convenience:
    ``brier`` / ``brier_score``, ``ece`` / ``expected_calibration_error``,
    and ``n``.
    """
    n = len(examples)
    if n == 0:
        return {
            "brier": 0.0,
            "brier_score": 0.0,
            "ece": 0.0,
            "expected_calibration_error": 0.0,
            "n": 0,
        }
    brier = sum((e.score - (1.0 if e.correct else 0.0)) ** 2 for e in examples) / n

    bins = 10
    ece = 0.0
    for b in range(bins):
        lo = b / bins
        hi = (b + 1) / bins
        if b == bins - 1:
            members = [e for e in examples if lo <= e.score <= hi]
        else:
            members = [e for e in examples if lo <= e.score < hi]
        if not members:
            continue
        avg_score = sum(e.score for e in members) / len(members)
        frac_correct = sum(1 for e in members if e.correct) / len(members)
        ece += (len(members) / n) * abs(frac_correct - avg_score)

    return {
        "brier": brier,
        "brier_score": brier,
        "ece": ece,
        "expected_calibration_error": ece,
        "n": n,
    }
