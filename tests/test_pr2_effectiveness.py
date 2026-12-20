"""Tests for PR 2 effectiveness & production hardening."""

from __future__ import annotations

import random
import time

import pytest
from fastapi.testclient import TestClient

from reflex.api.app import create_app
from reflex.compiler.head import LocalHead, LocalHeadBackend, featurize, train_head
from reflex.core.backend import BackendResult
from reflex.core.cascade import Cascade
from reflex.core.policy import Policy
from reflex.core.spec import Action, DecisionSpec, DecisionType, Mode
from reflex.observability import AuditLog, audit_records
from reflex.storage import Store


def _score_spec(tiers: list[str] | None = None) -> DecisionSpec:
    return DecisionSpec(
        id="pr2.score",
        version="1.0.0",
        type=DecisionType.SCORE,
        range=(0.0, 1.0),
        mode=Mode.ACTIVE,
        tiers=tiers or ["local"],
    )


def _policy() -> Policy:
    return Policy(
        id="pr2.pol",
        version="1.0.0",
        spec_id="pr2.score",
        accept_min_score=0.5,
        action_on_accept=Action.ALLOW,
        support=60,
        min_support_met=True,
    )


def _head() -> LocalHead:
    return train_head(
        [({"a": "yes"}, True), ({"a": "no"}, False)],
        version="1.0.0",
    )


# --- 1. Bounded memory caps ------------------------------------------------


def test_audit_log_max_entries_caps_memory_but_keeps_full_disk_file(tmp_path) -> None:
    audit_path = tmp_path / "audit.jsonl"
    log = AuditLog(audit_path, max_entries=5)
    cascade = Cascade(_score_spec(), _policy(), {"local": LocalHeadBackend(_head())}, audit_log=log)
    for i in range(12):
        cascade.evaluate({"a": "yes", "i": i}, decision_id=f"d-{i}")
    assert len(log.entries) == 5
    assert [e["decision_id"] for e in log.entries] == [f"d-{i}" for i in range(7, 12)]
    assert len(AuditLog.read(audit_path)) == 12
    log.close()


def test_audit_log_rejects_negative_max_entries() -> None:
    with pytest.raises(ValueError):
        AuditLog(max_entries=-1)


def test_cascade_idempotency_lru_cap_evicts_oldest() -> None:
    cascade = Cascade(
        _score_spec(),
        _policy(),
        {"local": LocalHeadBackend(_head())},
        max_idempotency_keys=2,
    )
    r1 = cascade.evaluate({"a": "yes", "x": 1}, idempotency_key="k1")
    r2 = cascade.evaluate({"a": "yes", "x": 2}, idempotency_key="k2")
    # Touch k1 so k2 becomes LRU
    assert cascade.evaluate({"a": "yes", "x": 1}, idempotency_key="k1").decision_id == r1.decision_id
    # Insert k3 -> evicts k2, keeps k1 and k3
    cascade.evaluate({"a": "yes", "x": 3}, idempotency_key="k3")
    assert len(cascade._by_idempotency_key) == 2
    assert ("k1", "default") in cascade._by_idempotency_key
    assert ("k2", "default") not in cascade._by_idempotency_key
    assert ("k3", "default") in cascade._by_idempotency_key
    assert r2.decision_id != cascade.evaluate({"a": "yes", "x": 2}, idempotency_key="k2").decision_id


def test_create_app_enforces_audit_and_idempotency_caps() -> None:
    store = Store(":memory:")
    try:
        app = create_app(store, max_audit_entries=4, max_idempotency_keys=2)
        app.register_decision(_score_spec(), {"local": LocalHeadBackend(_head())}, policy=_policy())
        client = TestClient(app)
        for i in range(6):
            resp = client.post(
                "/v1/decisions/pr2.score:evaluate",
                json={"state": {"a": "yes", "i": i}, "idempotency_key": f"k-{i}"},
            )
            assert resp.status_code == 200
        assert len(app.state.audit_log.entries) == 4
        assert not hasattr(app.state, "idempotency")
        assert len(app.state.cascades["pr2.score"]._by_idempotency_key) == 2
    finally:
        store.close()




def test_create_app_idempotency_isolates_tenants_and_state_conflicts() -> None:
    store = Store(":memory:")
    try:
        app = create_app(store, max_audit_entries=100, max_idempotency_keys=10)
        app.register_decision(_score_spec(), {"local": LocalHeadBackend(_head())}, policy=_policy())
        client = TestClient(app)

        r1 = client.post(
            "/v1/decisions/pr2.score:evaluate",
            json={"state": {"a": "yes", "v": 1}, "tenant": "tenant-a", "idempotency_key": "shared-k"},
        )
        assert r1.status_code == 200
        d1 = r1.json()["decision_id"]

        # Exact replay for same tenant + same state returns same decision without duplicate persistence
        r1_replay = client.post(
            "/v1/decisions/pr2.score:evaluate",
            json={"state": {"a": "yes", "v": 1}, "tenant": "tenant-a", "idempotency_key": "shared-k"},
        )
        assert r1_replay.status_code == 200
        assert r1_replay.json()["decision_id"] == d1
        assert len(store.list_records("pr2.score")) == 1

        # Different tenant with the same idempotency key must never receive tenant-a's record
        r_other_tenant = client.post(
            "/v1/decisions/pr2.score:evaluate",
            json={"state": {"a": "yes", "v": 1}, "tenant": "tenant-b", "idempotency_key": "shared-k"},
        )
        assert r_other_tenant.status_code == 200
        assert r_other_tenant.json()["decision_id"] != d1

        # Same tenant + same key + different state must re-evaluate instead of replaying stale record
        r_conflict = client.post(
            "/v1/decisions/pr2.score:evaluate",
            json={"state": {"a": "no", "v": 2}, "tenant": "tenant-a", "idempotency_key": "shared-k"},
        )
        assert r_conflict.status_code == 200
        assert r_conflict.json()["decision_id"] != d1
        assert len(store.list_records("pr2.score")) == 3
    finally:
        store.close()


# --- 2. Per-tier deadline propagation --------------------------------------


class _SlowAbstainBackend:
    def __init__(self, name: str, sleep_s: float) -> None:
        self.name = name
        self.version = "1.0.0"
        self.sleep_s = sleep_s
        self.seen_deadlines: list[int] = []

    def decide(self, spec: DecisionSpec, state: dict, deadline_ms: int) -> BackendResult:
        self.seen_deadlines.append(deadline_ms)
        time.sleep(self.sleep_s)
        return BackendResult(
            backend_name=self.name,
            backend_version=self.version,
            answer=None,
            abstained=True,
            abstain_reason="escalate",
            latency_ms=self.sleep_s * 1000.0,
            cost_estimate=0.0,
        )


def test_cascade_propagates_remaining_deadline_across_tiers() -> None:
    spec = _score_spec(tiers=["t1", "t2"])
    b1 = _SlowAbstainBackend("b1", sleep_s=0.04)
    b2 = _SlowAbstainBackend("b2", sleep_s=0.0)
    cascade = Cascade(spec, _policy(), {"t1": b1, "t2": b2}, deadline_ms=200)
    cascade.evaluate({"a": "yes"})
    assert len(b1.seen_deadlines) == 1
    assert len(b2.seen_deadlines) == 1
    assert b2.seen_deadlines[0] < b1.seen_deadlines[0]
    assert b2.seen_deadlines[0] <= 175


def test_cascade_short_circuits_when_deadline_exhausted_and_passes_audit() -> None:
    spec = _score_spec(tiers=["t1", "t2"])
    b1 = _SlowAbstainBackend("b1", sleep_s=0.06)
    b2 = _SlowAbstainBackend("b2", sleep_s=0.0)
    cascade = Cascade(spec, _policy(), {"t1": b1, "t2": b2}, deadline_ms=30)
    rec = cascade.evaluate({"a": "yes"})
    assert len(b1.seen_deadlines) == 1
    assert len(b2.seen_deadlines) == 0  # Tier 2 never invoked after budget exhausted
    assert rec.abstain_reason == "deadline_exceeded"
    assert rec.attempts[-1].tier == "t2"
    assert rec.attempts[-1].abstained is True
    assert rec.attempts[-1].abstain_reason == "deadline_exceeded"
    assert audit_records([rec], {spec.id: spec}) == []




def test_cascade_one_ms_deadline_still_invokes_tier_one() -> None:
    spec = _score_spec(tiers=["t1"])
    b1 = _SlowAbstainBackend("b1", sleep_s=0.0)
    cascade = Cascade(spec, _policy(), {"t1": b1}, deadline_ms=1)
    rec = cascade.evaluate({"a": "yes"})
    assert len(b1.seen_deadlines) == 1
    assert b1.seen_deadlines[0] == 1
    assert rec.abstain_reason != "deadline_exceeded"


# --- 3. LocalHead numeric bucketing + LOO temperature scaling --------------


def test_featurize_numeric_bucketing_generalizes_unseen_values() -> None:
    f1 = featurize({"salary": 185_000})
    f2 = featurize({"salary": 192_000})
    assert any(t.startswith("salary:num=") for t in (f1 & f2))

    rng = random.Random(99)
    train = [({"salary": rng.randint(150_000, 250_000)}, True) for _ in range(60)] + [
        ({"salary": rng.randint(50_000, 95_000)}, False) for _ in range(60)
    ]
    test = [({"salary": rng.randint(150_000, 250_000)}, True) for _ in range(100)] + [
        ({"salary": rng.randint(50_000, 95_000)}, False) for _ in range(100)
    ]
    head = train_head(train)
    acc = sum(1 for s, y in test if (head.score(s) >= 0.5) == y) / len(test)
    assert acc >= 0.90


def test_local_head_temperature_scaling_and_overflow_safety() -> None:
    rng = random.Random(123)
    words = [f"w{i}" for i in range(120)]
    train = []
    for _ in range(200):
        pos = rng.random() < 0.5
        toks = [rng.choice(words[:60] if pos else words[60:]) if rng.random() < 0.25 else rng.choice(words) for _ in range(20)]
        if rng.random() < 0.6:
            p = rng.choice(words[:20] if pos else words[60:80])
            toks.extend([f"{p}_a", f"{p}_b", f"{p}_c", f"{p}_d"])
        train.append(({"text": " ".join(toks)}, pos))

    head = train_head(train)
    assert hasattr(head, "temperature")
    assert head.temperature > 1.0
    assert head.content_hash() == train_head(train).content_hash()

    # Extreme logits must not overflow math.exp
    extreme = LocalHead(
        weights={"x=1": -10_000.0},
        bias=0.0,
        trained_on=2,
        fit_set_hash="h",
    )
    s = extreme.score({"x": 1})
    assert 0.0 <= s <= 1.0
