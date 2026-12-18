"""Tests for reflex.observability (design doc S5 storage/observability, S7 metrics).

Invariant under test, in plain words: every execution carries a complete
audit record: an accepted answer always traces to a valid attempt, and
totals cover all attempts.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from reflex.core.records import DecisionRecord, Outcome, TierAttempt
from reflex.core.spec import Action, DecisionSpec, DecisionType, Mode
from reflex.observability import AuditLog, audit_records, compute_metrics

SPEC = DecisionSpec(
    id="score-spec",
    version="1",
    type=DecisionType.SCORE,
    range=(0.0, 1.0),
    tiers=["rules", "model"],
)
SPECS = {SPEC.id: SPEC}


def make_attempt(
    attempt_id: str = "a1",
    tier: str = "rules",
    answer=None,
    abstained: bool = False,
    invalid: bool = False,
    latency_ms: float = 10.0,
    cost_estimate: float = 0.0,
) -> TierAttempt:
    return TierAttempt(
        attempt_id=attempt_id,
        tier=tier,
        backend_name="fake-backend",
        backend_version="1",
        answer=answer,
        abstained=abstained,
        abstain_reason="no opinion" if abstained else None,
        invalid=invalid,
        invalid_reason="failed validation" if invalid else None,
        latency_ms=latency_ms,
        cost_estimate=cost_estimate,
    )


def make_record(
    decision_id: str = "d1",
    attempts: list[TierAttempt] | None = None,
    answer=None,
    accepted: bool = False,
    action: Action | None = None,
    abstain_reason: str | None = None,
    spec: DecisionSpec = SPEC,
    total_latency_ms: float | None = None,
    total_cost: float | None = None,
) -> DecisionRecord:
    attempts = attempts if attempts is not None else []
    if total_latency_ms is None:
        total_latency_ms = sum(a.latency_ms for a in attempts)
    if total_cost is None:
        total_cost = sum(a.cost_estimate for a in attempts)
    return DecisionRecord(
        decision_id=decision_id,
        timestamp="2026-12-18T00:00:00Z",
        spec_id=spec.id,
        spec_version=spec.version,
        spec_hash=spec.content_hash(),
        state_hash="state-hash",
        feature_manifest=["x"],
        attempts=attempts,
        answer=answer,
        accepted=accepted,
        action=action,
        abstain_reason=abstain_reason,
        mode=Mode.ACTIVE,
        total_latency_ms=total_latency_ms,
        total_cost=total_cost,
    )


def accepted_record(decision_id: str, answer=0.8, tier: str = "rules") -> DecisionRecord:
    return make_record(
        decision_id=decision_id,
        attempts=[make_attempt(tier=tier, answer=answer, cost_estimate=0.125)],
        answer=answer,
        accepted=True,
        action=Action.ALLOW,
    )


# ---------------------------------------------------------------- metrics


def metrics_fixture():
    """Four records; every expected number below is computed by hand."""
    r1 = make_record(
        "d1",
        attempts=[make_attempt("a1", "rules", answer=0.8, latency_ms=10.0, cost_estimate=0.125)],
        answer=0.8,
        accepted=True,
        action=Action.ALLOW,
    )
    r2 = make_record(
        "d2",
        attempts=[
            make_attempt("a1", "rules", abstained=True, latency_ms=5.0, cost_estimate=0.0),
            make_attempt("a2", "model", answer=0.3, latency_ms=50.0, cost_estimate=0.5),
        ],
        answer=0.3,
        accepted=True,
        action=Action.ALLOW,
    )
    r3 = make_record(
        "d3",
        attempts=[
            make_attempt("a1", "rules", abstained=True, latency_ms=5.0, cost_estimate=0.0),
            make_attempt("a2", "model", invalid=True, latency_ms=20.0, cost_estimate=0.25),
        ],
        answer=None,
        accepted=False,
        abstain_reason="no tier produced a valid answer",
    )
    r4 = make_record(
        "d4",
        attempts=[make_attempt("a1", "model", answer=0.4, latency_ms=30.0, cost_estimate=0.25)],
        answer=0.4,
        accepted=False,
        action=Action.ASK,
    )
    outcomes = [
        Outcome(outcome_id="o1", decision_id="d1", label=0.8, source="human", observed_at="2026-12-18T01:00:00Z"),
        Outcome(outcome_id="o2", decision_id="d2", label=0.9, source="human", observed_at="2026-12-18T01:00:00Z"),
        Outcome(outcome_id="o3", decision_id="d3", label=0.1, source="human", observed_at="2026-12-18T01:00:00Z"),
    ]
    return [r1, r2, r3, r4], outcomes


def test_metrics_math_hand_computed():
    records, outcomes = metrics_fixture()
    report = compute_metrics(SPEC.id, records, outcomes)

    assert report.spec_id == SPEC.id
    assert report.decisions == 4
    assert report.accepted == 2
    assert report.coverage == 0.5
    # Only d3 has no valid answer (abstain + invalid attempts).
    assert report.abstention_rate == 0.25
    # Only d3 has answer None and accepted False.
    assert report.fallback_rate == 0.25
    # 1 invalid attempt out of 6 total attempts.
    assert report.invalid_output_rate == pytest.approx(1 / 6)
    # Latencies sorted: [10, 25, 30, 55]; nearest-rank p50 -> rank 2, p95 -> rank 4.
    assert report.latency_p50_ms == 25.0
    assert report.latency_p95_ms == 55.0
    # Costs: 0.125 + 0.5 + 0.25 + 0.25.
    assert report.total_cost == 1.125
    assert report.cost_per_accepted == 0.5625
    assert report.per_tier_attempts == {"rules": 3, "model": 3}
    assert report.per_tier_accepts == {"rules": 1, "model": 1}
    # Labeled accepted records: d1 (label matches) and d2 (label differs).
    assert report.selective_risk == 0.5
    assert report.labeled == 3
    assert report.unlabeled == 1


def test_metrics_no_labels_and_no_accepts():
    records, _ = metrics_fixture()
    report = compute_metrics(SPEC.id, records, [])
    assert report.selective_risk is None
    assert report.labeled == 0
    assert report.unlabeled == 4

    empty = compute_metrics(SPEC.id, [], [])
    assert empty.decisions == 0
    assert empty.coverage == 0.0
    assert empty.cost_per_accepted is None
    assert empty.selective_risk is None


# ------------------------------------------------------------------ audit


def test_audit_clean_fixture():
    records, _ = metrics_fixture()
    assert audit_records(records, SPECS) == []


def test_audit_catches_wrong_spec_hash():
    record = accepted_record("d1").model_copy(update={"spec_hash": "0" * 64})
    violations = audit_records([record], SPECS)
    assert len(violations) == 1
    assert "spec_hash" in violations[0]


def test_audit_catches_accepted_without_matching_attempt():
    record = make_record(
        "d1",
        attempts=[make_attempt(answer=0.5)],
        answer=0.9,  # no attempt produced this answer
        accepted=True,
        action=Action.ASK,
    )
    violations = audit_records([record], SPECS)
    assert len(violations) == 1
    assert "accepted" in violations[0]


def test_audit_catches_allow_with_invalid_answer():
    # Score 1.5 is outside the spec range (0, 1); the attempt matches, so
    # only the allow/validation invariant can fire.
    record = make_record(
        "d1",
        attempts=[make_attempt(answer=1.5)],
        answer=1.5,
        accepted=True,
        action=Action.ALLOW,
    )
    violations = audit_records([record], SPECS)
    assert len(violations) == 1
    assert "allow" in violations[0]


def test_audit_catches_understated_totals():
    record = accepted_record("d1").model_copy(
        update={"total_latency_ms": 1.0, "total_cost": 0.0}
    )
    violations = audit_records([record], SPECS)
    assert len(violations) == 2
    assert any("total_latency_ms" in v for v in violations)
    assert any("total_cost" in v for v in violations)


def test_audit_catches_duplicate_decision_id():
    violations = audit_records([accepted_record("d1"), accepted_record("d1")], SPECS)
    assert len(violations) == 1
    assert "duplicate" in violations[0]


def test_audit_catches_empty_trace_without_reason():
    record = make_record("d1", attempts=[], answer=None, accepted=False)
    violations = audit_records([record], SPECS)
    assert len(violations) == 1
    assert "empty trace" in violations[0]

    # An explicit abstain_reason makes an attempt-less record clean.
    explained = make_record(
        "d1", attempts=[], answer=None, accepted=False,
        abstain_reason="spec disabled for tenant",
    )
    assert audit_records([explained], SPECS) == []


# --------------------------------------------------------------- audit log


def test_audit_log_writes_metadata_only(tmp_path):
    secret_answer = "top-secret-answer"
    record = make_record(
        "d1",
        attempts=[make_attempt(answer=secret_answer)],
        answer=secret_answer,
        accepted=True,
        action=Action.ALLOW,
    )
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    log.emit(record)
    log.emit(accepted_record("d2"))

    text = path.read_text(encoding="utf-8")
    assert secret_answer not in text
    assert "state-hash" not in text

    lines = AuditLog.read(path)
    assert lines[0] == {
        "decision_id": "d1",
        "spec_id": SPEC.id,
        "action": "allow",
        "accepted": True,
        "tier_of_answer": "rules",
        "timestamp": "2026-12-18T00:00:00Z",
    }
    assert lines[1]["decision_id"] == "d2"
    assert AuditLog.read(tmp_path / "missing.jsonl") == []


# ------------------------------------------------------------- hypothesis


@st.composite
def well_formed_records(draw) -> list[DecisionRecord]:
    """Random records that satisfy the audit invariants by construction:
    totals are the sums over attempts, and an accepted record's answer is
    always copied from one of its own valid attempts."""
    count = draw(st.integers(min_value=1, max_value=6))
    records = []
    for i in range(count):
        attempts = []
        for j in range(draw(st.integers(min_value=1, max_value=3))):
            attempts.append(
                make_attempt(
                    attempt_id=f"a{i}-{j}",
                    tier=draw(st.sampled_from(["rules", "model"])),
                    answer=draw(
                        st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False)
                    ),
                    latency_ms=draw(
                        st.floats(min_value=0.0, max_value=100.0, allow_nan=False, allow_infinity=False)
                    ),
                    cost_estimate=draw(
                        st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False)
                    ),
                )
            )
        accepted = draw(st.booleans())
        if accepted:
            answer = attempts[0].answer
            action = draw(st.sampled_from([Action.ALLOW, Action.ASK, Action.BLOCK]))
        else:
            answer = draw(st.one_of(st.none(), st.just(attempts[0].answer)))
            action = draw(st.sampled_from([None, Action.ASK, Action.BLOCK]))
        records.append(
            make_record(
                decision_id=f"d{i}",
                attempts=attempts,
                answer=answer,
                accepted=accepted,
                action=action,
            )
        )
    return records


@given(well_formed_records())
@settings(max_examples=50, deadline=None)
def test_audit_accepts_every_well_formed_record_set(records):
    assert audit_records(records, SPECS) == []
