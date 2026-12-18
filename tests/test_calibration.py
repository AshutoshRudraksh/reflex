"""Tests for PR5: calibration, drift, rollback.

Property under test (stated in plain words):
    "rollback restores the exact prior policy state."
i.e. for any sequence of policy activations, rolling back restores a
policy whose content_hash equals the hash of the policy that was active
immediately before the last activation.
"""

from __future__ import annotations

import math
import random

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from reflex.calibration import (
    LabeledExample,
    PolicyRegistry,
    calibration_metrics,
    detect_drift,
    fit_policy,
    population_stability_index,
    risk_coverage_curve,
)
from reflex.core.hashing import content_hash
from reflex.core.spec import DecisionSpec, DecisionType


def _spec(**overrides):
    kwargs = dict(
        id="spec-1",
        version="1",
        type=DecisionType.SCORE,
        range=(0.0, 1.0),
        risk_target=0.05,
        min_support=30,
    )
    kwargs.update(overrides)
    return DecisionSpec(**kwargs)


def _policy(pid: str, version: str, spec_id: str = "spec-1") -> dict:
    return {
        "id": pid,
        "version": version,
        "spec_id": spec_id,
        "accept_min_score": 0.5,
        "accept_answers": None,
        "action_on_accept": "allow",
        "support": 100,
        "min_support_met": True,
        "fit_set_hash": content_hash([pid, version]),
    }


# (a) Seeded simulation -------------------------------------------------------

def test_seeded_simulation_held_out_risk():
    rng = random.Random(7)
    examples = []
    for _ in range(600):
        score = rng.random()
        correct = rng.random() < score
        examples.append(LabeledExample(score=score, correct=correct))
    fit_set, held_out = examples[:300], examples[300:]
    spec = _spec()
    result = fit_policy(spec, fit_set, policy_id="pol-1", version="1")

    if not result.guarantee_established:
        # Allowed outcome per spec: no guarantee, nothing asserted about risk.
        assert result.chosen_threshold is None
        assert result.policy["accept_min_score"] == 2.0
        assert result.policy["accept_answers"] == []
        return

    assert result.chosen_threshold is not None
    assert result.support >= spec.min_support
    # Coverage > 0 when guarantee established.
    chosen_point = [p for p in result.curve if p.threshold == result.chosen_threshold][0]
    assert chosen_point.coverage > 0

    accepted = [e for e in held_out if e.score >= result.chosen_threshold]
    assert accepted, "chosen threshold should accept some held-out examples in this simulation"
    realized_risk = sum(1 for e in accepted if not e.correct) / len(accepted)
    assert realized_risk <= spec.risk_target + 0.03


# (b) Curve monotonicity + hand-checked fixture ------------------------------

def test_curve_hand_checked_and_monotone():
    examples = [
        LabeledExample(score=0.9, correct=True),
        LabeledExample(score=0.8, correct=False),
        LabeledExample(score=0.5, correct=True),
        LabeledExample(score=0.2, correct=False),
    ]
    curve = risk_coverage_curve(examples)
    by_t = {p.threshold: p for p in curve}

    assert by_t[math.inf].coverage == 0.0
    assert by_t[math.inf].selective_risk == 0.0
    assert by_t[math.inf].support == 0

    assert by_t[0.9].coverage == pytest.approx(0.25)
    assert by_t[0.9].selective_risk == pytest.approx(0.0)
    assert by_t[0.9].support == 1

    assert by_t[0.8].coverage == pytest.approx(0.5)
    assert by_t[0.8].selective_risk == pytest.approx(0.5)
    assert by_t[0.8].support == 2

    assert by_t[0.5].coverage == pytest.approx(0.75)
    assert by_t[0.5].selective_risk == pytest.approx(1 / 3)
    assert by_t[0.5].support == 3

    assert by_t[0.2].coverage == pytest.approx(1.0)
    assert by_t[0.2].selective_risk == pytest.approx(0.5)
    assert by_t[0.2].support == 4

    # Coverage non-increasing as threshold rises.
    ascending = sorted(curve, key=lambda p: p.threshold)
    coverages = [p.coverage for p in ascending]
    # ascending threshold -> coverage should go down or stay equal when read
    # from lowest to highest threshold; check pairwise in rising order reversed:
    # Sorted by threshold ascending, coverage is non-increasing.
    assert all(
        ascending[i].coverage >= ascending[i + 1].coverage
        for i in range(len(ascending) - 1)
    ), f"coverages by ascending threshold: {coverages}"


def test_fit_no_qualifying_threshold_accepts_nothing():
    # All incorrect: selective risk is 1.0 at every non-empty threshold.
    examples = [LabeledExample(score=0.9, correct=False) for _ in range(50)]
    result = fit_policy(_spec(), examples, policy_id="p", version="1")
    assert result.guarantee_established is False
    assert result.chosen_threshold is None
    assert result.policy["accept_min_score"] == 2.0
    assert result.policy["accept_answers"] == []
    assert result.policy["min_support_met"] is False
    assert result.policy["action_on_accept"] == "allow"
    assert result.policy["spec_id"] == "spec-1"


# (c) Determinism ------------------------------------------------------------

def test_fit_determinism():
    rng = random.Random(3)
    examples = [
        LabeledExample(score=rng.random(), correct=rng.random() < 0.7, subgroup="a" if i % 2 else None)
        for i in range(120)
    ]
    spec = _spec(min_support=10, risk_target=0.4)
    r1 = fit_policy(spec, examples, policy_id="p", version="1")
    r2 = fit_policy(spec, list(reversed(examples)), policy_id="p", version="1")
    r3 = fit_policy(spec, examples, policy_id="p", version="1")
    assert r1 == r3
    assert r1.policy["fit_set_hash"] == r2.policy["fit_set_hash"]
    assert r1 == r2  # order of examples must not matter


# (d) Drift ------------------------------------------------------------------

def test_drift_identical_distributions_no_drift():
    rng = random.Random(11)
    ref = [rng.random() for _ in range(500)]
    cur = [rng.random() for _ in range(500)]
    report = detect_drift(ref, cur, reference_coverage=0.5, current_coverage=0.52)
    assert report.psi < 0.2
    assert report.drifted is False
    assert report.reference_n == 500 and report.current_n == 500
    # PSI of a distribution against itself is (near) zero.
    assert population_stability_index(ref, ref) == pytest.approx(0.0, abs=1e-9)


def test_drift_shifted_distribution_drifts():
    rng = random.Random(11)
    ref = [rng.random() for _ in range(500)]
    cur = [min(1.0, s + 0.3) for s in (rng.random() for _ in range(500))]
    report = detect_drift(ref, cur, reference_coverage=0.5, current_coverage=0.5)
    assert report.drifted is True
    assert report.psi > 0.2


def test_drift_coverage_delta_alone_triggers():
    rng = random.Random(1)
    ref = [rng.random() for _ in range(200)]
    report = detect_drift(ref, list(ref), reference_coverage=0.5, current_coverage=0.75)
    assert report.coverage_delta == pytest.approx(0.25)
    assert report.drifted is True


# (e) Brier / ECE ------------------------------------------------------------

def test_brier_ece_perfect_predictor():
    examples = [LabeledExample(score=1.0, correct=True) for _ in range(50)] + [
        LabeledExample(score=0.0, correct=False) for _ in range(50)
    ]
    m = calibration_metrics(examples)
    assert m["brier"] == pytest.approx(0.0, abs=1e-9)
    assert m["ece"] == pytest.approx(0.0, abs=1e-9)
    assert m["n"] == 100


def test_brier_ece_worst_predictor():
    examples = [LabeledExample(score=1.0, correct=False) for _ in range(10)]
    m = calibration_metrics(examples)
    assert m["brier"] == pytest.approx(1.0)
    assert m["ece"] == pytest.approx(1.0)


# Registry basics ------------------------------------------------------------

def test_registry_activate_active_history_rollback():
    reg = PolicyRegistry()
    p1, p2 = _policy("p", "1"), _policy("p", "2")
    assert reg.active("spec-1") is None
    reg.activate(p1)
    assert reg.active("spec-1") == p1
    reg.activate(p2)
    assert reg.active("spec-1") == p2
    assert reg.history("spec-1") == [p1, p2]
    restored = reg.rollback("spec-1")
    assert restored == p1
    assert content_hash(restored) == content_hash(p1)
    assert reg.active("spec-1") == p1
    with pytest.raises(LookupError):
        reg.rollback("spec-1")
    with pytest.raises(ValueError):
        reg.activate({"id": "x"})  # missing spec_id


# (f) Hypothesis property: rollback restores the exact prior policy state ----

@settings(max_examples=60, deadline=None)
@given(versions=st.lists(st.integers(min_value=0, max_value=10_000), min_size=2, max_size=12, unique=True))
def test_rollback_restores_exact_prior_policy(versions):
    reg = PolicyRegistry()
    policies = [_policy("p", str(v)) for v in versions]
    hashes_before_last = None
    for i, pol in enumerate(policies):
        if i == len(policies) - 1:
            hashes_before_last = content_hash(reg.active("spec-1"))
        reg.activate(pol)
    restored = reg.rollback("spec-1")
    assert content_hash(restored) == hashes_before_last
    assert restored == policies[-2]
    assert content_hash(reg.active("spec-1")) == hashes_before_last
