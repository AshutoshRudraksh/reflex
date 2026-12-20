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

Risk certification (v0.2 A1)
----------------------------
v0.1 selected the threshold whose *empirical* selective risk was within
the target (plug-in selection). That certifies nothing: on PR5's own fit
set (1 error in 31 accepted against a 0.05 target) the exact one-sided
95% Clopper-Pearson upper bound is 0.1441, roughly 3x the target, and a
200-seed re-run of the PR5 protocol breached the target in ~75% of the
runs where a "guarantee" was established (research synthesis 2026-12-18,
lanes 1/2/8/12).

v0.2 certifies instead, with a **fixed-sequence test** in the
Learn-then-Test / RCPS style: candidate thresholds that meet the
support floor are tested from high to low, each at the spec's
``risk_confidence`` level (one-sided Clopper-Pearson upper bound
``<= spec.risk_target``), the sequence stops at the first failure, and
the certified threshold is the last one that passed before it.
Fixed-sequence testing controls the family-wise error rate at
``delta = 1 - risk_confidence`` for any ordering and any dependence
between the tests — a false certification requires rejecting the first
true null in the sequence, an event whose probability is at most delta
because that step is a level-delta test — so no multiplicity correction
and no monotonicity assumption is needed. The known cost is power: a
noisy failure at a conservative threshold stops the sequence before
lower thresholds are reached, even ones that would have passed alone.
That failure direction is safe (it certifies less, never more).

(The alternative, Bonferroni-corrected simultaneous bounds over the
whole candidate grid, was implemented first and measured: at the PR5
settings it certified 0 of 200 seeded fits — a vacuous gate. The
measurement is in the PR10 proof folder; fixed-sequence is both the
literature-standard control for threshold search and strictly more
powerful here.)

Support floor: ``spec.min_support`` remains a caller floor, but the
effective floor is at least :func:`min_support_for` — the smallest
accepted count for which even zero errors could certify the target at
the spec's confidence (59 for target 0.05 at 95%; 29 for 0.10 at 95%).
Below that floor certification is mathematically impossible, whatever
the empirical risk says.
"""

from __future__ import annotations

import math

from pydantic import BaseModel, ConfigDict, Field, field_validator

from reflex.core.hashing import content_hash
from reflex.core.spec import DecisionSpec

#: Sentinel threshold above any legal score: policy accepts nothing.
ACCEPT_NOTHING_THRESHOLD = 2.0


# --- Clopper-Pearson upper bound (pure stdlib) ------------------------------
#
# The one-sided upper bound is the beta quantile
#     CP_upper(k, n, conf) = BetaInv(conf; k + 1, n - k),
# computed here with a continued-fraction regularized incomplete beta
# (Numerical Recipes betacf) inverted by bisection. No scipy: the core's
# only dependency stays pydantic.


def _betacf(a: float, b: float, x: float) -> float:
    max_iter, eps, fpmin = 200, 3e-14, 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        step = d * c
        h *= step
        if abs(step - 1.0) < eps:
            break
    return h


def _regularized_beta(x: float, a: float, b: float) -> float:
    """Regularized incomplete beta I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    log_bt = (
        math.lgamma(a + b)
        - math.lgamma(a)
        - math.lgamma(b)
        + a * math.log(x)
        + b * math.log1p(-x)
    )
    bt = math.exp(log_bt)
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def clopper_pearson_upper(errors: int, n: int, confidence: float) -> float:
    """One-sided Clopper-Pearson upper bound on a binomial proportion.

    The value ``u`` such that, if the true error rate were ``u``, the
    probability of observing at most ``errors`` errors in ``n`` trials is
    ``1 - confidence``. Equivalently ``BetaInv(confidence; errors + 1,
    n - errors)``. ``n == 0`` certifies nothing and returns 1.0.
    """
    if errors < 0 or errors > n:
        raise ValueError("errors must satisfy 0 <= errors <= n")
    if n <= 0:
        return 1.0
    if errors >= n:
        return 1.0
    if not 0.0 < confidence < 1.0:
        raise ValueError("confidence must lie in (0, 1)")
    if errors == 0:
        return -math.expm1(math.log1p(-confidence) / n)
    lo, hi = errors / n, 1.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        # P(X <= errors) under p=mid is I_{1-mid}(n - errors, errors + 1);
        # it decreases as mid grows. We want it equal to 1 - confidence.
        cdf = _regularized_beta(1.0 - mid, n - errors, errors + 1)
        if cdf > 1.0 - confidence:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def min_support_for(risk_target: float, confidence: float) -> int | None:
    """Smallest accepted count at which zero errors can certify a target.

    Solves ``clopper_pearson_upper(0, n, confidence) <= risk_target`` for
    the minimal ``n`` (closed form ``ceil(log(1 - confidence) /
    log(1 - risk_target))``, then adjusted against the exact bound).
    Returns None when no finite support can certify (target <= 0).
    """
    if risk_target <= 0.0:
        return None
    if risk_target >= 1.0:
        return 0
    n = math.ceil(math.log(1.0 - confidence) / math.log(1.0 - risk_target))
    while clopper_pearson_upper(0, n, confidence) > risk_target:
        n += 1
    while n > 0 and clopper_pearson_upper(0, n - 1, confidence) <= risk_target:
        n -= 1
    return n


class LabeledExample(BaseModel):
    model_config = ConfigDict(frozen=True)

    score: float
    correct: bool
    subgroup: str | None = None

    @field_validator("score")
    @classmethod
    def _score_must_be_finite(cls, v: float) -> float:
        # A NaN score silently corrupts threshold grouping (NaN != NaN)
        # — in the PR10 cumulative curve walk it hung the fitter
        # outright (adversarial finding, fixed here at the contract
        # boundary). Non-finite scores are rejected, never fitted.
        if not math.isfinite(v):
            raise ValueError("score must be finite")
        return v


class CurvePoint(BaseModel):
    model_config = ConfigDict(frozen=True)

    threshold: float
    coverage: float
    selective_risk: float
    support: int  # accepted count
    errors: int = 0  # incorrect among accepted
    # One-sided Clopper-Pearson upper bound on the accepted-set risk at
    # the spec's confidence, filled in by fit_policy for every candidate
    # the fixed-sequence test actually reached (None before fitting,
    # below the derived certification floor, or past the sequence's
    # stopping point).
    risk_upper_bound: float | None = None


class FitResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    policy: dict
    curve: list[CurvePoint]
    chosen_threshold: float | None
    support: int
    guarantee_established: bool
    # v0.2 A1: the certified upper bound at the chosen threshold (None
    # when no guarantee was established), the confidence it was certified
    # at, the derived minimum support for the (target, confidence) pair,
    # and the number of candidate thresholds the fixed-sequence test
    # actually tested before it stopped or exhausted the grid.
    risk_bound: float | None = None
    confidence: float | None = None
    min_support_required: int | None = None
    candidates_tested: int = 0
    # Calibration metrics (Brier score, ECE) of the fit examples'
    # scores, computed by fit_policy on every fit so a certified policy
    # never ships without its calibration record attached.
    calibration: dict | None = None


def risk_coverage_curve(examples: list[LabeledExample]) -> list[CurvePoint]:
    """Risk-coverage curve over candidate thresholds.

    Candidates are the sorted unique scores, descending, plus ``+inf``
    (accept none, listed first as it is the largest threshold). For a
    threshold ``t``: accepted = examples with ``score >= t``;
    ``coverage = accepted / total``; ``selective_risk`` is the fraction
    incorrect among accepted (0.0 when none are accepted).
    """
    total = len(examples)
    points: list[CurvePoint] = [
        CurvePoint(
            threshold=math.inf, coverage=0.0, selective_risk=0.0, support=0, errors=0
        )
    ]
    # Cumulative walk over scores in descending order: identical points
    # to the naive per-threshold rescan, in O(n log n) instead of
    # O(n * distinct thresholds).
    ordered = sorted(examples, key=lambda e: e.score, reverse=True)
    support = 0
    incorrect = 0
    i = 0
    while i < len(ordered):
        t = ordered[i].score
        while i < len(ordered) and ordered[i].score == t:
            support += 1
            if not ordered[i].correct:
                incorrect += 1
            i += 1
        points.append(
            CurvePoint(
                threshold=t,
                coverage=(support / total) if total else 0.0,
                selective_risk=(incorrect / support) if support else 0.0,
                support=support,
                errors=incorrect,
            )
        )
    return points


def _fit_set_hash(examples: list[LabeledExample]) -> str:
    # Sort key normalizes subgroup (None sorts as ""): raw tuple sort
    # raises TypeError on mixed None/str subgroups (pre-existing v0.1
    # defect in this path, caught by the PR10 adversarial pass).
    tuples = sorted(
        ((e.score, e.correct, e.subgroup) for e in examples),
        key=lambda t: (t[0], t[1], "" if t[2] is None else t[2]),
    )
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

    v0.2 A1 certification rule (fixed-sequence, Learn-then-Test style):
    candidate thresholds meeting the effective support floor
    ``max(spec.min_support, min_support_for(target, confidence))`` are
    tested from high to low, each at the spec's ``risk_confidence``
    (one-sided Clopper-Pearson upper bound ``<= spec.risk_target``). The
    sequence stops at the first failure; the certified threshold is the
    last candidate that passed before it (the largest coverage in the
    passing prefix). When the first candidate already fails, or no
    candidate meets the floor, the policy accepts nothing and
    ``guarantee_established`` is False — an empirical risk inside the
    target is *not* a guarantee and never establishes one.

    Deterministic: the curve and the sorted-tuple hash depend only on
    the multiset of examples, not their order.
    """
    curve = risk_coverage_curve(examples)
    fit_hash = _fit_set_hash(examples)

    confidence = spec.risk_confidence
    derived_min = min_support_for(spec.risk_target, confidence)
    effective_min = (
        max(spec.min_support, derived_min)
        if derived_min is not None
        else len(examples) + 1  # target <= 0: nothing can certify
    )

    # The fixed sequence: floor-meeting finite thresholds, high to low
    # (the curve is already in that order).
    sequence = [
        p
        for p in curve
        if math.isfinite(p.threshold) and p.support >= effective_min
    ]
    bounds: dict[float, float] = {}
    chosen: CurvePoint | None = None
    tested = 0
    for p in sequence:
        bound = clopper_pearson_upper(p.errors, p.support, confidence)
        bounds[p.threshold] = bound
        tested += 1
        if bound <= spec.risk_target:
            chosen = p.model_copy(update={"risk_upper_bound": bound})
        else:
            break
    if bounds:
        curve = [
            p.model_copy(update={"risk_upper_bound": bounds[p.threshold]})
            if p.threshold in bounds
            else p
            for p in curve
        ]
    candidates = tested

    guarantee = chosen is not None
    if guarantee:
        assert chosen is not None
        accept_min_score: float = chosen.threshold
        accept_answers = None
        support = chosen.support
        chosen_threshold: float | None = chosen.threshold
        risk_bound: float | None = chosen.risk_upper_bound
    else:
        accept_min_score = ACCEPT_NOTHING_THRESHOLD
        accept_answers = []
        support = 0
        chosen_threshold = None
        risk_bound = None

    policy: dict = {
        "id": policy_id,
        "version": version,
        "spec_id": spec.id,
        "accept_min_score": accept_min_score,
        "accept_answers": accept_answers,
        "action_on_accept": "allow",
        "support": support,
        "min_support_met": bool(support >= effective_min and guarantee),
        "fit_set_hash": fit_hash,
        "risk_confidence": confidence,
        "risk_bound": risk_bound,
    }
    return FitResult(
        policy=policy,
        curve=curve,
        chosen_threshold=chosen_threshold,
        support=support,
        guarantee_established=guarantee,
        risk_bound=risk_bound,
        confidence=confidence,
        min_support_required=derived_min,
        candidates_tested=candidates,
        calibration=calibration_metrics(examples),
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
    bins = 10
    brier_sum = 0.0
    bin_counts = [0] * bins
    bin_score_sums = [0.0] * bins
    bin_correct_counts = [0] * bins
    # Canonical accumulation order: float sums are order-sensitive at
    # the last bit, and these metrics are attached to FitResult, whose
    # determinism contract is that example order must not matter.
    examples = sorted(examples, key=lambda e: (e.score, e.correct))
    for e in examples:
        s = e.score
        diff = s - (1.0 if e.correct else 0.0)
        brier_sum += diff * diff
        if 0.0 <= s <= 1.0:
            b = int(s * bins)
            if b >= bins:
                b = bins - 1
            while b > 0 and s < b / bins:
                b -= 1
            while b < bins - 1 and s >= (b + 1) / bins:
                b += 1
            bin_counts[b] += 1
            bin_score_sums[b] += s
            if e.correct:
                bin_correct_counts[b] += 1

    brier = brier_sum / n
    ece = 0.0
    for b in range(bins):
        cnt = bin_counts[b]
        if cnt == 0:
            continue
        avg_score = bin_score_sums[b] / cnt
        frac_correct = bin_correct_counts[b] / cnt
        ece += (cnt / n) * abs(frac_correct - avg_score)

    return {
        "brier": brier,
        "brier_score": brier,
        "ece": ece,
        "expected_calibration_error": ece,
        "n": n,
    }
