"""Tests for v0.2 A1: bound-based risk certification (PR10).

Properties under test, in plain words:

1. The Clopper-Pearson upper bound is a bound: it never sits below the
   empirical rate, it tightens as support grows at fixed errors, it
   loosens as errors grow at fixed support, and at zero errors it equals
   the closed form 1 - (1 - conf) ** (1 / n).
2. min_support_for is the exact derived floor: zero errors in that many
   accepted certifies the target, one fewer accepted cannot.
3. PINNED REGRESSION (PR5): the fit case PR5 shipped on — 1 error in 31
   accepted against a 0.05 target, threshold 0.8842665555254468 — must
   now be REJECTED. Its exact 95% CP upper bound is 0.1441 (research
   synthesis, coordinator-recomputed), ~3x the target.
4. Multiple-testing control is fixed-sequence (LTT style): candidate
   thresholds are tested from high to low at the spec's confidence, the
   sequence stops at the first failure, and nothing below a failure is
   certified — even if it would have passed on its own.
5. Fit soundness: whenever fit_policy establishes a guarantee, the
   chosen threshold carries a certified bound within the target and
   support at or above the derived floor; whenever it does not, the
   policy accepts nothing.
"""

from __future__ import annotations

import math
import random

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from reflex.calibration.fit import (
    ACCEPT_NOTHING_THRESHOLD,
    LabeledExample,
    clopper_pearson_upper,
    fit_policy,
    min_support_for,
)
from reflex.core.spec import DecisionSpec, DecisionType


def _spec(**overrides):
    kwargs = dict(
        id="spec-cert",
        version="1",
        type=DecisionType.SCORE,
        range=(0.0, 1.0),
        risk_target=0.05,
        risk_confidence=0.95,
        min_support=30,
    )
    kwargs.update(overrides)
    return DecisionSpec(**kwargs)


# --- 1. CP bound: exact values and closed form -------------------------------

def test_cp_bound_matches_synthesis_numbers():
    # Every number below was recomputed independently by the research
    # coordinator (synthesis 2026-12-18) from PR5's published figures.
    assert clopper_pearson_upper(1, 31, 0.95) == pytest.approx(0.1441, abs=1e-3)
    assert clopper_pearson_upper(2, 34, 0.95) == pytest.approx(0.1738, abs=1e-3)
    assert clopper_pearson_upper(0, 30, 0.95) == pytest.approx(0.0950, abs=1e-3)
    assert clopper_pearson_upper(0, 59, 0.95) <= 0.05


def test_cp_bound_zero_errors_closed_form():
    for n in (1, 5, 29, 59, 200):
        for conf in (0.9, 0.95, 0.99):
            assert clopper_pearson_upper(0, n, conf) == pytest.approx(
                1.0 - (1.0 - conf) ** (1.0 / n), abs=1e-9
            )


def test_cp_bound_degenerate_inputs():
    assert clopper_pearson_upper(0, 0, 0.95) == 1.0
    assert clopper_pearson_upper(7, 7, 0.95) == 1.0
    with pytest.raises(ValueError):
        clopper_pearson_upper(1, 10, 1.5)


@settings(max_examples=500, deadline=None)
@given(
    errors=st.integers(min_value=0, max_value=40),
    extra=st.integers(min_value=0, max_value=360),
    conf=st.sampled_from([0.9, 0.95, 0.99]),
)
def test_cp_bound_is_a_bound_and_monotone(errors, extra, conf):
    n = errors + extra
    if n == 0:
        return
    bound = clopper_pearson_upper(errors, n, conf)
    assert errors / n <= bound <= 1.0
    # More support at the same error count never loosens the bound.
    assert clopper_pearson_upper(errors, n + 25, conf) <= bound + 1e-12
    # More errors at the same support never tightens it.
    if errors < n:
        assert clopper_pearson_upper(errors + 1, n, conf) >= bound - 1e-12


# --- 2. Derived minimum support ----------------------------------------------

@pytest.mark.parametrize(
    "target,conf,expected",
    [(0.05, 0.95, 59), (0.10, 0.95, 29), (0.05, 0.99, 90), (0.10, 0.90, 22)],
)
def test_min_support_for_pinned_pairs(target, conf, expected):
    assert min_support_for(target, conf) == expected


@settings(max_examples=500, deadline=None)
@given(
    target=st.floats(min_value=0.01, max_value=0.4, allow_nan=False),
    conf=st.sampled_from([0.9, 0.95, 0.99]),
)
def test_min_support_for_is_exact_floor(target, conf):
    n = min_support_for(target, conf)
    assert n is not None and n >= 1
    assert clopper_pearson_upper(0, n, conf) <= target
    assert clopper_pearson_upper(0, n - 1, conf) > target


def test_min_support_for_impossible_target():
    assert min_support_for(0.0, 0.95) is None


# --- 3. PINNED REGRESSION: the PR5 fit case ----------------------------------

PR5_THRESHOLD = 0.8842665555254468


def _pr5_fit_set() -> list[LabeledExample]:
    """The exact PR5 fit set: PR5.md's seeded generator, first 300."""
    rng = random.Random(7)
    examples = []
    for _ in range(600):
        score = rng.random()
        examples.append(LabeledExample(score=score, correct=rng.random() < score))
    return examples[:300]


def test_pinned_pr5_threshold_is_rejected():
    spec = _spec()  # target 0.05, conf 0.95, min_support 30 (PR5's spec)
    result = fit_policy(spec, _pr5_fit_set(), policy_id="pol-pr5", version="1")
    # The threshold v0.1 shipped must not be chosen...
    assert result.chosen_threshold != PR5_THRESHOLD
    # ...and on this fit set no guarantee may be established at all: the
    # support floor alone (59) exceeds the PR5 fit's accepted count at
    # any threshold whose bound could pass.
    assert result.guarantee_established is False
    assert result.policy["accept_min_score"] == ACCEPT_NOTHING_THRESHOLD
    assert result.policy["accept_answers"] == []
    assert result.policy["risk_bound"] is None
    assert result.min_support_required == 59
    # The PR5 point itself: 1 error / 31 accepted, empirical risk 0.0323
    # (inside the old plug-in rule) but bound 0.1441 — the defect in one
    # line.
    point = next(p for p in result.curve if p.threshold == PR5_THRESHOLD)
    assert (point.support, point.errors) == (31, 1)
    assert point.selective_risk == pytest.approx(1 / 31)
    assert clopper_pearson_upper(1, 31, 0.95) > spec.risk_target


def test_pinned_pr5_shape_fixture_rejected():
    # Hand-built replica of the PR5 shape: a top threshold accepting
    # exactly 31 examples with exactly 1 error (empirical 0.0323 <=
    # 0.05, so the v0.1 plug-in rule chose it), filler below.
    examples = [LabeledExample(score=0.9, correct=True) for _ in range(30)]
    examples.append(LabeledExample(score=0.9, correct=False))
    examples += [LabeledExample(score=0.3, correct=False) for _ in range(69)]
    result = fit_policy(_spec(), examples, policy_id="p", version="1")
    assert result.chosen_threshold != 0.9
    assert result.guarantee_established is False


# --- 4. Fixed-sequence multiple-testing control -------------------------------

def _grid_dataset() -> list[LabeledExample]:
    """101 distinct candidate thresholds; the top point (2 errors in 100
    accepted) has unadjusted bound 0.0616 <= 0.10 but grid-corrected
    (Bonferroni over K=101) bound 0.1147 > 0.10."""
    examples = [LabeledExample(score=0.95, correct=True) for _ in range(98)]
    examples += [LabeledExample(score=0.95, correct=False) for _ in range(2)]
    for i in range(40):  # distinct scores 0.600..0.639, all correct
        examples.append(LabeledExample(score=0.600 + i * 0.001, correct=True))
    for i in range(60):  # distinct scores 0.300..0.359, all correct
        examples.append(LabeledExample(score=0.300 + i * 0.001, correct=True))
    return examples


def test_fixed_sequence_uses_unadjusted_confidence_per_step():
    spec = _spec(risk_target=0.10, min_support=30)
    result = fit_policy(spec, _grid_dataset(), policy_id="p", version="1")
    assert result.guarantee_established is True
    top = next(p for p in result.curve if p.threshold == 0.95)
    # The bound recorded at the top point is the per-step (unadjusted)
    # 95% bound, NOT a grid-corrected one.
    assert top.risk_upper_bound == pytest.approx(
        clopper_pearson_upper(2, 100, 0.95), abs=1e-9
    )
    assert top.risk_upper_bound <= 0.10 < clopper_pearson_upper(
        2, 100, 1 - 0.05 / 101
    )
    # Every step passed, so the sequence reaches the lowest threshold.
    assert result.chosen_threshold == pytest.approx(0.300)
    assert result.risk_bound is not None and result.risk_bound <= 0.10


def test_fixed_sequence_stops_at_first_failure():
    # Top candidate (3 errors in 30 accepted, bound 0.2386 > 0.10) fails;
    # the lower candidate (0 errors in 200) would pass on its own but
    # sits BELOW the failure, so the sequence must never certify it.
    examples = [LabeledExample(score=0.95, correct=True) for _ in range(27)]
    examples += [LabeledExample(score=0.95, correct=False) for _ in range(3)]
    examples += [LabeledExample(score=0.80, correct=True) for _ in range(200)]
    spec = _spec(risk_target=0.10, min_support=30)
    result = fit_policy(spec, examples, policy_id="p", version="1")
    assert result.guarantee_established is False
    assert result.chosen_threshold is None
    lower = next(p for p in result.curve if p.threshold == 0.80)
    assert lower.risk_upper_bound is None  # never tested: sequence stopped


# --- 5. Fit soundness property -------------------------------------------------

_score_sets = st.lists(
    st.tuples(
        st.floats(min_value=0.0, max_value=1.0, allow_nan=False),
        st.booleans(),
    ),
    min_size=0,
    max_size=80,
)


@settings(max_examples=500, deadline=None)
@given(
    pairs=_score_sets,
    target=st.sampled_from([0.05, 0.10, 0.20]),
    conf=st.sampled_from([0.90, 0.95]),
    min_support=st.sampled_from([0, 10, 30]),
)
def test_fit_soundness(pairs, target, conf, min_support):
    examples = [LabeledExample(score=s, correct=c) for s, c in pairs]
    spec = _spec(risk_target=target, risk_confidence=conf, min_support=min_support)
    result = fit_policy(spec, examples, policy_id="p", version="1")
    derived = min_support_for(target, conf)
    effective_min = max(min_support, derived) if derived is not None else math.inf

    if result.guarantee_established:
        chosen = next(
            p for p in result.curve if p.threshold == result.chosen_threshold
        )
        assert chosen.risk_upper_bound is not None
        assert chosen.risk_upper_bound <= target
        assert chosen.support >= effective_min
        assert result.risk_bound == chosen.risk_upper_bound
        assert result.policy["accept_min_score"] == result.chosen_threshold
        assert result.policy["risk_bound"] == result.risk_bound
        assert result.policy["risk_confidence"] == conf
        assert result.policy["min_support_met"] is True
    else:
        assert result.chosen_threshold is None
        assert result.risk_bound is None
        assert result.policy["accept_min_score"] == ACCEPT_NOTHING_THRESHOLD
        assert result.policy["accept_answers"] == []
        assert result.policy["min_support_met"] is False

    # Fixed-sequence fingerprint: among floor-meeting candidates sorted
    # by threshold descending, the points carrying a bound form a
    # prefix, every bound in the prefix but the last is <= target, and
    # the last is either <= target (sequence exhausted) or the failure
    # that stopped it.
    floor_points = [
        p
        for p in result.curve
        if math.isfinite(p.threshold) and p.support >= effective_min
    ]
    floor_points.sort(key=lambda p: p.threshold, reverse=True)
    bounded = [p for p in floor_points if p.risk_upper_bound is not None]
    assert bounded == floor_points[: len(bounded)]
    for p in bounded[:-1]:
        assert p.risk_upper_bound <= target
    assert result.candidates_tested == len(bounded)
