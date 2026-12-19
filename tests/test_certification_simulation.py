"""Breach-rate simulations for v0.2 A1 (PR10), reduced-seed in-suite
versions. The full 200-seed runs are gate artifacts in the PR10 proof
folder (breach_simulation.py / breach_simulation_attainable.py).

Protocol A (PR5 settings): fit n=300, generator of PR5 (correct with
probability = score), spec target 0.05 / conf 0.95 / min_support 30.
The v0.1 plug-in rule (recomputed from the same curve) certifies often
and breaches on a large share of its certifications. The v0.2 rule must
breach never; at these settings it is expected to certify (almost)
nothing, because 300 examples from this generator do not contain the
evidence a 0.05 bound at 95% requires — that vacuity is reported, not
hidden, and Protocol B exists to show the fitter is not simply a
reject-everything machine.

Protocol B (attainable settings): fit n=1500, a stronger scorer
(correct with probability 1 - (1 - score) ** 3), same spec. The v0.2
rule must certify on most seeds, and its breach rate (breach = chosen
threshold's selective risk on an independent 20000-example evaluation
set exceeds the target) must sit at or below the nominal delta = 0.05
within simulation tolerance: rate <= delta + 3 * sqrt(delta (1-delta) /
certified), the binomial sampling tolerance at the observed count. The
guarantee is a rate bound, not a promise of zero breaches: at
delta = 0.05, roughly 1 false certification in 20 is what the math
admits, and the fixed sequence deliberately walks the bound close to
the target, so borderline seeds are expected.
"""

from __future__ import annotations

import math
import random

from reflex.calibration.fit import LabeledExample, fit_policy, risk_coverage_curve
from reflex.core.spec import DecisionSpec, DecisionType

TARGET = 0.05
SPEC = DecisionSpec(
    id="sim", version="1", type=DecisionType.SCORE, range=(0.0, 1.0),
    risk_target=TARGET, risk_confidence=0.95, min_support=30,
)
SEEDS = range(40)


def _gen(rng: random.Random, n: int, p_correct) -> list[LabeledExample]:
    out = []
    for _ in range(n):
        s = rng.random()
        out.append(LabeledExample(score=s, correct=rng.random() < p_correct(s)))
    return out


def _eval_risk(examples: list[LabeledExample], threshold: float) -> float | None:
    accepted = [e for e in examples if e.score >= threshold]
    if not accepted:
        return None
    return sum(1 for e in accepted if not e.correct) / len(accepted)


def _old_rule_threshold(fit_set: list[LabeledExample]) -> float | None:
    curve = risk_coverage_curve(fit_set)
    qualifying = [
        p for p in curve
        if p.selective_risk <= TARGET and p.support >= SPEC.min_support
        and p.threshold != float("inf")
    ]
    if not qualifying:
        return None
    best = max(p.coverage for p in qualifying)
    return min(p.threshold for p in qualifying if p.coverage == best)


def test_breach_simulation_pr5_settings():
    new_cert = new_breach = old_cert = old_breach = 0
    for seed in SEEDS:
        fit_set = _gen(random.Random(seed), 300, lambda s: s)
        eval_set = _gen(random.Random(seed + 1_000_000), 20000, lambda s: s)

        result = fit_policy(SPEC, fit_set, policy_id="sim", version="1")
        if result.guarantee_established:
            new_cert += 1
            r = _eval_risk(eval_set, result.chosen_threshold)
            if r is not None and r > TARGET:
                new_breach += 1

        old_t = _old_rule_threshold(fit_set)
        if old_t is not None:
            old_cert += 1
            r = _eval_risk(eval_set, old_t)
            if r is not None and r > TARGET:
                old_breach += 1

    # The v0.2 rule breaches never (the gate property).
    assert new_breach == 0
    # At PR5 settings it certifies (almost) nothing — reported honestly.
    assert new_cert <= 2
    # The v0.1 rule, same seeds, certifies often and breaches on most of
    # its certifications (the defect A1 removes).
    assert old_cert >= 20
    assert old_breach / old_cert >= 0.5


def test_breach_simulation_attainable_settings():
    strong = lambda s: 1.0 - (1.0 - s) ** 3  # noqa: E731
    cert = breach = 0
    for seed in SEEDS:
        fit_set = _gen(random.Random(seed), 1500, strong)
        eval_set = _gen(random.Random(seed + 2_000_000), 20000, strong)
        result = fit_policy(SPEC, fit_set, policy_id="sim", version="1")
        if result.guarantee_established:
            cert += 1
            r = _eval_risk(eval_set, result.chosen_threshold)
            if r is not None and r > TARGET:
                breach += 1
    # Where the evidence exists, the fitter certifies; its breach rate
    # stays at/below nominal delta within the binomial tolerance.
    assert cert >= 30, f"certified only {cert}/40 at attainable settings"
    tolerance = 3 * math.sqrt(0.05 * 0.95 / cert)
    assert breach / cert <= 0.05 + tolerance, (
        f"breach rate {breach}/{cert} = {breach / cert:.3f} exceeds "
        f"delta + tolerance = {0.05 + tolerance:.3f}"
    )
