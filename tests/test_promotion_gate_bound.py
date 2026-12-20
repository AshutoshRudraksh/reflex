"""Promotion gate: bound-based risk check (post-Grok-critique fix).

The v0.2 promotion gate judged selective risk with the plug-in estimate
(errors / accepted) while fit_policy already certified with a one-sided
Clopper-Pearson upper bound — the gate contradicted the system's own
certification rule. These tests pin the corrected contract:

- the gate fails when the plug-in estimate is within target but the CP
  upper bound at the gate's confidence is not;
- the gate passes when support is large enough for the bound to clear;
- a caller-supplied calibration set intersecting the certification set
  fails the gate, and the report records whether the check ran;
- fit_policy attaches calibration metrics to every FitResult.
"""

from __future__ import annotations

import random

from reflex.calibration.fit import LabeledExample, calibration_metrics, fit_policy
from reflex.compiler.gate import promotion_gate
from reflex.compiler.head import train_head
from reflex.core.spec import DecisionSpec, DecisionType

_POS = {"title": "engineer", "description": "deploy llm agents python"}
_NEG = {"title": "analyst", "description": "payroll tax forms audit"}


def _fresh(state: dict, label: bool, tag: float):
    s = dict(state)
    s["seq"] = tag
    return (s, label)


def _head_and_frozen(n_pos: int = 15, n_neg: int = 15, flip: int = 0):
    """A good head trained on its own pool; a disjoint frozen set.

    ``flip`` frozen positives get their labels flipped to False, which
    manufactures exactly ``flip`` accepted errors for the head.
    """
    rng = random.Random(11)
    train = []
    for i in range(60):
        base, label = (_POS, True) if i % 2 == 0 else (_NEG, False)
        train.append(_fresh(base, label, rng.random()))
    head = train_head(train)
    frozen = []
    for i in range(n_pos):
        frozen.append(_fresh(_POS, True, 1000.0 + i))
    for i in range(n_neg):
        frozen.append(_fresh(_NEG, False, 2000.0 + i))
    for i in range(flip):
        state, _ = frozen[i]
        frozen[i] = (state, False)
    return head, frozen


def test_gate_fails_when_plugin_within_target_but_bound_is_not():
    head, frozen = _head_and_frozen(flip=1)
    report = promotion_gate(head, frozen, threshold=0.6, risk_target=0.10)
    # Plug-in selective risk is 1/15 ~ 0.067, within the 0.10 target...
    assert report.selective_risk <= 0.10
    # ...but the 95% CP upper bound on 1 error in 15 accepted is ~0.28.
    assert report.selective_risk_upper is not None
    assert report.selective_risk_upper > 0.10
    assert report.passed is False
    assert any("upper bound" in r for r in report.reasons)


def test_gate_passes_when_support_makes_the_bound_clear():
    head, frozen = _head_and_frozen(n_pos=30, n_neg=30, flip=0)
    report = promotion_gate(head, frozen, threshold=0.6, risk_target=0.10)
    assert report.selective_risk_upper is not None
    assert report.selective_risk_upper <= 0.10
    assert report.passed, report.reasons


def test_gate_records_calibration_overlap():
    head, frozen = _head_and_frozen(n_pos=30, n_neg=30, flip=0)
    overlapping = [frozen[0], frozen[1]]
    report = promotion_gate(
        head, frozen, threshold=0.6, risk_target=0.10, calibration=overlapping
    )
    assert report.calibration_overlap == 2
    assert report.passed is False
    assert any("calibration" in r for r in report.reasons)

    disjoint = [_fresh(_POS, True, 3000.0), _fresh(_NEG, False, 3001.0)]
    report = promotion_gate(
        head, frozen, threshold=0.6, risk_target=0.10, calibration=disjoint
    )
    assert report.calibration_overlap == 0
    assert report.passed, report.reasons

    report = promotion_gate(head, frozen, threshold=0.6, risk_target=0.10)
    assert report.calibration_overlap is None


def test_fit_result_carries_calibration_metrics():
    spec = DecisionSpec(
        id="spec-1",
        version="1",
        type=DecisionType.SCORE,
        range=(0.0, 1.0),
        risk_target=0.05,
        min_support=30,
    )
    examples = [
        LabeledExample(score=0.9, correct=True),
        LabeledExample(score=0.8, correct=True),
        LabeledExample(score=0.2, correct=False),
        LabeledExample(score=0.1, correct=False),
    ] * 20
    result = fit_policy(spec, examples, policy_id="p1", version="1")
    assert result.calibration is not None
    assert result.calibration == calibration_metrics(examples)
    assert "brier" in result.calibration and "ece" in result.calibration
