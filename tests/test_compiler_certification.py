"""Tests for v0.2 compiler certification hygiene (PR10, Grok catch A1.3).

The v0.1 promotion gate certified a head on the caller's word about the
frozen set — and the shipped usage passed the head's own 21 training
examples as that set (research lane 7: leave-one-out on the same
examples collapses agreement to 8/21). The gate now verifies
disjointness from the head's own per-example training hashes:

- a certification set intersecting the training set FAILS the gate;
- a head carrying no training hashes is unverifiable and FAILS;
- train / calibrate / certify splits are disjoint and covering by
  construction, so an honest pipeline can always be built.
"""

from __future__ import annotations

import random

from hypothesis import given, settings
from hypothesis import strategies as st

from reflex.compiler.gate import promotion_gate, split_train_calibrate_certify
from reflex.compiler.head import example_hash, train_head


def _synthetic_pool(n: int = 120, seed: int = 42):
    """A cleanly separable labeled pool (deterministic)."""
    rng = random.Random(seed)
    pool = []
    for i in range(n):
        if i % 2 == 0:
            pool.append(
                ({"title": "engineer", "description": "deploy llm agents python"},
                 True)
            )
        else:
            pool.append(
                ({"title": "analyst", "description": "payroll tax forms audit"},
                 False)
            )
        # jitter: an irrelevant field that must not affect the split logic
        pool[-1][0]["seq"] = rng.random()
    return pool


def test_gate_refuses_to_certify_on_training_examples():
    pool = _synthetic_pool(24)
    head = train_head(pool)
    report = promotion_gate(head, pool, threshold=0.6, risk_target=0.10)
    assert report.passed is False
    assert report.training_overlap == len(pool)
    assert any("intersects the training set" in r for r in report.reasons)


def test_gate_refuses_unverifiable_head():
    from reflex.compiler.head import LocalHead

    pool = _synthetic_pool(24)
    head = LocalHead(
        version="1.0.0", weights={}, bias=0.0, trained_on=0,
        fit_set_hash="manual", training_hashes=[],
    )
    report = promotion_gate(head, pool, threshold=0.6, risk_target=0.10)
    assert report.passed is False
    assert report.training_overlap is None
    assert any("cannot be verified" in r for r in report.reasons)


def test_split_based_certification_passes_good_head_rejects_chance_head():
    # Pool sized so the certify split carries enough accepted support
    # for the gate's Clopper-Pearson bound to clear a 0.10 target at 0
    # errors (bound-based gate: certification needs >= 29 accepted).
    pool = _synthetic_pool(360)
    train, _calibrate, certify = split_train_calibrate_certify(pool)
    assert train and certify
    head = train_head(train)
    report = promotion_gate(head, certify, threshold=0.6, risk_target=0.10)
    assert report.training_overlap == 0
    assert report.passed, report.reasons
    # A head trained on signal-free noise (disjoint from the pool) must
    # not certify: its agreement on the certify split is chance-level.
    rng = random.Random(7)
    noise = [
        (
            {"title": "misc", "description": f"token{i} token{i + 1}"},
            i % 2 == 0,
        )
        for i in range(20)
    ]
    weak = train_head(noise)
    weak_report = promotion_gate(weak, certify, threshold=0.6, risk_target=0.10)
    assert weak_report.training_overlap == 0
    assert not weak_report.passed


@settings(max_examples=200, deadline=None)
@given(
    labels=st.lists(st.booleans(), min_size=0, max_size=40),
    seed=st.text(min_size=1, max_size=12),
)
def test_split_is_disjoint_covering_and_deterministic(labels, seed):
    pool = [({"title": f"case-{i}"}, label) for i, label in enumerate(labels)]
    train, calibrate, certify = split_train_calibrate_certify(pool, seed=seed)
    # Covering: every input example lands in exactly one split.
    assert len(train) + len(calibrate) + len(certify) == len(pool)
    h = lambda ex: example_hash(ex[0], ex[1])  # noqa: E731
    s_train = {h(e) for e in train}
    s_cal = {h(e) for e in calibrate}
    s_cert = {h(e) for e in certify}
    assert s_train.isdisjoint(s_cal)
    assert s_train.isdisjoint(s_cert)
    assert s_cal.isdisjoint(s_cert)
    # Deterministic and order-invariant.
    again = split_train_calibrate_certify(list(reversed(pool)), seed=seed)
    assert {h(e) for e in again[0]} == s_train
    assert {h(e) for e in again[1]} == s_cal
    assert {h(e) for e in again[2]} == s_cert
