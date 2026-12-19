"""Regression tests for the PR10 adversarial pass (5 survived findings).

Each test pins one defect the adversarial reviewer demonstrated with a
failing run (evidence: files/v02-build-2026-12-18/pr10-a1/adversarial/).
The statistical core (CP bound, derived floor, fixed sequence) survived
the pass untouched; all five findings were in identity/input handling.
"""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from reflex.calibration.fit import LabeledExample, fit_policy, risk_coverage_curve
from reflex.compiler.gate import promotion_gate
from reflex.compiler.head import example_hash, train_head
from reflex.core.spec import DecisionSpec


def _spec(**kw):
    base = dict(
        id="s", version="1", type="score", range=(0.0, 1.0),
        risk_target=0.10, min_support=5,
    )
    base.update(kw)
    return DecisionSpec(**base)


# Finding 3 (critical, PR10-introduced): one NaN score hung the
# cumulative curve walk forever. Non-finite scores are now rejected at
# the LabeledExample contract boundary.
def test_nan_and_infinite_scores_are_rejected():
    for bad in (math.nan, math.inf, -math.inf):
        with pytest.raises(ValidationError):
            LabeledExample(score=bad, correct=True)


def test_curve_walk_terminates_on_legal_scores():
    examples = [
        LabeledExample(score=s, correct=s >= 0.5)
        for s in (0.0, 0.25, 0.5, 0.5, 0.75, 1.0)
    ]
    points = risk_coverage_curve(examples)
    assert points  # terminates and produces the curve


# Finding 5 (pre-existing in this path): mixed None/str subgroups with
# tied (score, correct) crashed _fit_set_hash's raw tuple sort.
def test_fit_with_mixed_subgroups_does_not_crash():
    examples = [
        LabeledExample(score=0.9, correct=True, subgroup=None),
        LabeledExample(score=0.9, correct=True, subgroup="a"),
        LabeledExample(score=0.1, correct=False, subgroup=None),
        LabeledExample(score=0.1, correct=False, subgroup="b"),
    ] * 10
    fit = fit_policy(_spec(), examples, policy_id="p", version="1")
    assert fit.policy["fit_set_hash"]


# Finding 1: example identity split equal examples (1 vs 1.0 vs True).
def test_example_hash_unifies_python_equal_numbers():
    assert example_hash({"x": 1}, True) == example_hash({"x": 1.0}, True)
    assert example_hash({"x": True}, True) == example_hash({"x": 1}, True)
    assert example_hash({"x": 0}, False) == example_hash({"x": False}, False)
    assert example_hash({"x": 1}, True) != example_hash({"x": 2}, True)
    assert example_hash({"x": 1}, True) != example_hash({"x": 1}, False)


# Finding 4: featurized identity merged distinct examples (dict payload
# dropped, case folded) -> false leakage refusals. Identity is exact now.
def test_example_hash_distinguishes_dict_payloads_and_case():
    a = example_hash({"title": "Engineer", "meta": {"team": "core"}}, True)
    b = example_hash({"title": "Engineer", "meta": {"team": "other"}}, True)
    c = example_hash({"title": "engineer", "meta": {"team": "core"}}, True)
    assert a != b
    assert a != c


def _separable_pool(n_per_class=30):
    pool = []
    for i in range(n_per_class):
        pool.append(({"signal": "strong", "idx": i}, True))
        pool.append(({"signal": "weak", "idx": i}, False))
    return pool


# Finding 1 at the gate: rewriting training values 1 -> 1.0 must not
# launder training data into a "disjoint" certification set.
def test_gate_catches_int_float_rewrite_of_training_data():
    train = [({"x": 1, "signal": "strong"}, True), ({"x": 0, "signal": "weak"}, False)] * 15
    head = train_head(train)
    rewritten = [({"x": 1.0, "signal": "strong"}, True)] * 5
    report = promotion_gate(head, rewritten, threshold=0.5, risk_target=0.10)
    assert report.passed is False
    assert report.training_overlap == 5


# Finding 2 (residual, bounded): a head whose training_hashes were
# swapped for an unrelated list no longer matches its commitment, so
# the gate refuses it as unverifiable. (A fully forged self-consistent
# head is outside the in-process trust boundary — see gate.py.)
def test_gate_refuses_head_with_inconsistent_training_hashes():
    head = train_head(_separable_pool())
    forged = head.model_copy(update={"training_hashes": ["0" * 64]})
    certify = [({"signal": "strong", "idx": 10_000 + i}, True) for i in range(5)]
    report = promotion_gate(forged, certify, threshold=0.5, risk_target=0.10)
    assert report.passed is False
    assert any("commitment" in r for r in report.reasons)


# Finding 4 at the gate: genuinely disjoint certification data that
# differs only in a dict payload must NOT be refused as leakage.
def test_gate_does_not_false_refuse_on_dict_payload_difference():
    train = [
        ({"signal": "strong", "meta": {"team": "core"}, "idx": i}, True)
        for i in range(15)
    ] + [
        ({"signal": "weak", "meta": {"team": "core"}, "idx": i}, False)
        for i in range(15)
    ]
    head = train_head(train)
    certify = [
        ({"signal": "strong", "meta": {"team": "other"}, "idx": 500 + i}, True)
        for i in range(10)
    ]
    report = promotion_gate(head, certify, threshold=0.5, risk_target=0.10)
    assert report.training_overlap == 0
