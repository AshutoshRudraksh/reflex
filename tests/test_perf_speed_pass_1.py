"""Tests for PR 1 pure-speed pass (zero behavior change)."""

from __future__ import annotations

import math
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from reflex.api.app import create_app
from reflex.calibration.fit import (
    LabeledExample,
    _regularized_beta,
    calibration_metrics,
    clopper_pearson_upper,
)
from reflex.compiler.head import LocalHead, LocalHeadBackend, train_head
from reflex.core.cascade import Cascade
from reflex.core.policy import Policy
from reflex.core.records import Outcome
from reflex.core.spec import Action, DecisionSpec, DecisionType, Mode
from reflex.observability import AuditLog
from reflex.storage import Store


def _make_spec() -> DecisionSpec:
    return DecisionSpec(
        id="perf.score",
        version="1.0.0",
        type=DecisionType.SCORE,
        range=(0.0, 1.0),
        mode=Mode.ACTIVE,
        tiers=["local"],
        field_permissions={"local": ["a", "b"]},
    )


def _make_policy() -> Policy:
    return Policy(
        id="perf.pol",
        version="1.0.0",
        spec_id="perf.score",
        accept_min_score=0.5,
        action_on_accept=Action.ALLOW,
        support=60,
        min_support_met=True,
    )


def _make_head() -> LocalHead:
    return train_head(
        [({"a": "yes", "b": 1}, True), ({"a": "no", "b": 0}, False)],
        version="1.0.0",
    )


def test_frozen_model_content_hash_cached_and_invalidated_on_model_copy() -> None:
    spec = _make_spec()
    policy = _make_policy()
    head = _make_head()

    with patch.object(DecisionSpec, "model_dump", wraps=spec.model_dump) as spy_s:
        h1 = spec.content_hash()
        h2 = spec.content_hash()
        assert h1 == h2
        assert spy_s.call_count == 1

    spec_shadow = spec.model_copy(update={"mode": Mode.SHADOW})
    assert spec_shadow.content_hash() != h1
    assert spec_shadow.content_hash() == DecisionSpec(
        id="perf.score",
        version="1.0.0",
        type=DecisionType.SCORE,
        range=(0.0, 1.0),
        mode=Mode.SHADOW,
        tiers=["local"],
        field_permissions={"local": ["a", "b"]},
    ).content_hash()

    with patch.object(Policy, "model_dump", wraps=policy.model_dump) as spy_p:
        p1 = policy.content_hash()
        p2 = policy.content_hash()
        assert p1 == p2
        assert spy_p.call_count == 1

    policy_v2 = policy.model_copy(update={"version": "2.0.0"})
    assert policy_v2.content_hash() != p1

    with patch.object(LocalHead, "model_dump", wraps=head.model_dump) as spy_h:
        hh1 = head.content_hash()
        hh2 = head.content_hash()
        assert hh1 == hh2
        assert spy_h.call_count == 1

    head_v2 = head.model_copy(update={"version": "2.0.0"})
    assert head_v2.content_hash() != hh1


def test_store_wal_mode_and_indexes_on_new_file_db(tmp_path) -> None:
    db_path = tmp_path / "perf.db"
    store = Store(str(db_path))
    try:
        journal = store._conn.execute("PRAGMA journal_mode").fetchone()[0]
        assert journal.lower() == "wal"
        indexes = {
            row[0]
            for row in store._conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            ).fetchall()
        }
        assert "idx_records_spec_ts" in indexes
        assert "idx_outcomes_decision" in indexes
    finally:
        store.close()


def test_metrics_endpoint_uses_single_query_and_matches_exact_counts(tmp_path) -> None:
    store = Store(str(tmp_path / "metrics.db"))
    try:
        spec = _make_spec()
        policy = _make_policy()
        backend = LocalHeadBackend(_make_head())
        app = create_app(store)
        app.register_decision(spec, {"local": backend}, policy=policy)
        cascade = Cascade(spec, policy, {"local": backend})
        for i in range(10):
            rec = cascade.evaluate({"a": "yes", "b": i}, decision_id=f"d-{i}")
            store.save_record(rec)
            if i % 2 == 0:
                store.attach_outcome(
                    Outcome(
                        outcome_id=f"o-{i}",
                        decision_id=f"d-{i}",
                        label=rec.answer,
                        source="test",
                        observed_at="2026-12-20T00:00:00Z",
                    )
                )
        client = TestClient(app)
        with patch.object(store, "outcomes_for", side_effect=AssertionError("N+1 call")):
            resp = client.get("/v1/metrics/perf.score")
        assert resp.status_code == 200
        body = resp.json()
        assert body["decisions"] == 10
        assert body["outcomes_attached"] == 5
    finally:
        store.close()


def test_audit_log_reuses_open_handle_and_flushes(tmp_path) -> None:
    audit_path = tmp_path / "sub" / "audit.jsonl"
    log = AuditLog(audit_path)
    spec = _make_spec()
    policy = _make_policy()
    cascade = Cascade(spec, policy, {"local": LocalHeadBackend(_make_head())}, audit_log=log)
    cascade.evaluate({"a": "yes", "b": 1})
    fh1 = getattr(log, "_fh", None)
    assert fh1 is not None and not fh1.closed
    cascade.evaluate({"a": "yes", "b": 2})
    assert log._fh is fh1
    # Immediate read before close sees both lines
    lines = AuditLog.read(audit_path)
    assert len(lines) == 2
    log.close()
    assert log._fh is None or log._fh.closed


def test_clopper_pearson_zero_errors_closed_form_matches_bisection() -> None:
    def _bisection(n: int, conf: float) -> float:
        lo, hi = 0.0, 1.0
        for _ in range(80):
            mid = 0.5 * (lo + hi)
            cdf = _regularized_beta(1.0 - mid, n, 1)
            if cdf > 1.0 - conf:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)

    ns = [1, 2, 5, 10, 29, 59, 60, 100, 250, 500, 1000, 5000]
    confs = [0.90, 0.95, 0.99]
    with patch("reflex.calibration.fit._regularized_beta", side_effect=AssertionError("should use O(1) closed form")):
        for conf in confs:
            for n in ns:
                got = clopper_pearson_upper(0, n, conf)
                # Verify against closed form directly inside the patch
                assert math.isclose(got, 1.0 - (1.0 - conf) ** (1.0 / n), rel_tol=1e-12, abs_tol=1e-14)
    # Compare against bisection outside the patch
    for conf in confs:
        for n in ns:
            assert math.isclose(
                clopper_pearson_upper(0, n, conf),
                _bisection(n, conf),
                rel_tol=1e-12,
                abs_tol=1e-14,
            )


def test_calibration_metrics_single_pass_matches_reference() -> None:
    examples = [
        LabeledExample(score=0.0, correct=False),
        LabeledExample(score=0.1, correct=False),
        LabeledExample(score=0.3, correct=True),
        LabeledExample(score=0.7, correct=True),
        LabeledExample(score=0.9999, correct=True),
        LabeledExample(score=1.0, correct=True),
    ]
    got = calibration_metrics(examples)
    # Reference 10-bin computation
    n = len(examples)
    brier_ref = sum((e.score - (1.0 if e.correct else 0.0)) ** 2 for e in examples) / n
    ece_ref = 0.0
    for b in range(10):
        lo, hi = b / 10, (b + 1) / 10
        members = [e for e in examples if (lo <= e.score <= hi if b == 9 else lo <= e.score < hi)]
        if members:
            ece_ref += (len(members) / n) * abs(
                sum(1 for e in members if e.correct) / len(members)
                - sum(e.score for e in members) / len(members)
            )
    assert math.isclose(got["brier"], brier_ref, rel_tol=1e-14, abs_tol=1e-15)
    assert math.isclose(got["ece"], ece_ref, rel_tol=1e-14, abs_tol=1e-15)
    assert got["n"] == n


def test_replays_batches_records_in_single_transaction(tmp_path) -> None:
    store = Store(str(tmp_path / "replays.db"))
    try:
        spec = _make_spec()
        policy = _make_policy()
        backend = LocalHeadBackend(_make_head())
        app = create_app(store)
        app.register_decision(spec, {"local": backend}, policy=policy)
        client = TestClient(app)
        with patch.object(store, "save_record", side_effect=AssertionError("per-record commit")):
            resp = client.post(
                "/v1/replays",
                json={"spec_id": "perf.score", "states": [{"a": "yes", "b": 1}, {"a": "no", "b": 0}]},
            )
        assert resp.status_code == 200
        assert len(resp.json()) == 2
        assert len(store.list_records("perf.score")) == 2
    finally:
        store.close()


def test_cascade_evaluate_hashes_state_once_on_idempotency_conflict() -> None:
    spec = _make_spec()
    policy = _make_policy()
    cascade = Cascade(spec, policy, {"local": LocalHeadBackend(_make_head())})
    cascade.evaluate({"a": "yes", "b": 1}, tenant="t1", idempotency_key="k1")
    with patch("reflex.core.cascade.content_hash", wraps=__import__("reflex.core.hashing", fromlist=["content_hash"]).content_hash) as spy_h:
        cascade.evaluate({"a": "yes", "b": 2}, tenant="t1", idempotency_key="k1")
        assert spy_h.call_count == 1
