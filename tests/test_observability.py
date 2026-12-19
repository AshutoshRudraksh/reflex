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
    hard: bool = False,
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
        hard=hard,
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
    policy_hash: str | None = None,
    mode: Mode = Mode.ACTIVE,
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
        policy_id="policy-1" if policy_hash else None,
        policy_version="1" if policy_hash else None,
        policy_hash=policy_hash,
        state_hash="state-hash",
        feature_manifest=["x"],
        attempts=attempts,
        answer=answer,
        accepted=accepted,
        action=action,
        abstain_reason=abstain_reason,
        mode=mode,
        total_latency_ms=total_latency_ms,
        total_cost=total_cost,
    )


def accepted_record(decision_id: str, answer=0.8, tier: str = "rules") -> DecisionRecord:
    # v0.2 A2: an accepted record carries its policy identity — the
    # fixture now sets policy_hash, as every production record does.
    return make_record(
        decision_id=decision_id,
        attempts=[make_attempt(tier=tier, answer=answer, cost_estimate=0.125)],
        answer=answer,
        accepted=True,
        action=Action.ALLOW,
        policy_hash="policy-hash",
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
        policy_hash="policy-hash",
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
        policy_hash="policy-hash",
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
        policy_hash="policy-hash",  # isolate invariant (b)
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
        policy_hash="policy-hash",  # isolate invariant (c)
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
        # v0.2 A2: mode and policy_hash joined the categorical line
        # (Grok A2 audit: the trail must show them). Still metadata
        # only — no answers, no state.
        "mode": "active",
        "policy_hash": None,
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
            # v0.2 A2 invariant (i), tightened by the PR11 adversarial
            # pass: a non-accepted record carrying an answer never
            # carries BLOCK, and an answerless one carries only the
            # spec's own fallback action (this fixture spec defers ->
            # ASK; a policy-less BLOCK belongs to a fail_closed spec).
            if answer is not None:
                action = draw(st.sampled_from([None, Action.ASK]))
            else:
                action = draw(st.sampled_from([None, Action.ASK]))
        records.append(
            make_record(
                decision_id=f"d{i}",
                attempts=attempts,
                answer=answer,
                accepted=accepted,
                action=action,
                # v0.2 A2 invariant (h): accepted records carry policy
                # identity — the generator's accepted records do too.
                policy_hash="policy-hash" if accepted else None,
            )
        )
    return records


@given(well_formed_records())
@settings(max_examples=50, deadline=None)
def test_audit_accepts_every_well_formed_record_set(records):
    assert audit_records(records, SPECS) == []


# --- v0.2 A2 audit invariants (g), (h) and the named exceptions -------------

FAIL_OPEN_SPEC = DecisionSpec(
    id="fail.open", version="1", type="score", range=(0.0, 1.0),
    mode="active", fallback="fail_open", tiers=["rules"],
)
FAIL_OPEN_SPECS = {FAIL_OPEN_SPEC.id: FAIL_OPEN_SPEC}


def test_audit_catches_shadow_record_with_action():
    record = make_record(
        "d1",
        attempts=[make_attempt(answer=0.8)],
        answer=0.8,
        accepted=False,
        action=Action.ALLOW,
        mode=Mode.SHADOW,
        policy_hash="policy-hash",
    )
    violations = audit_records([record], SPECS)
    assert any("shadow" in v and "action" in v for v in violations)


def test_audit_catches_accepted_without_policy_identity():
    record = make_record(
        "d1",
        attempts=[make_attempt(answer=0.8)],
        answer=0.8,
        accepted=True,
        action=Action.ALLOW,
        policy_hash=None,
    )
    violations = audit_records([record], SPECS)
    assert any("policy_hash is None" in v for v in violations)


def test_audit_hard_terminal_accept_without_policy_is_clean():
    # HARD_TERMINAL_EXCEPTION: a hard terminal answer is accepted by
    # construction even with no policy attached.
    record = make_record(
        "d1",
        attempts=[make_attempt(answer=0.8, hard=True)],
        answer=0.8,
        accepted=True,
        action=Action.BLOCK,
        policy_hash=None,
    )
    assert audit_records([record], SPECS) == []


def test_audit_fail_open_allow_is_the_named_exception():
    # FAIL_OPEN_ALLOW_EXCEPTION (P2): fail_open spec, no valid answer,
    # action allow with accepted=False and answer=None is the
    # documented disposition — not a violation.
    record = make_record(
        "d1",
        attempts=[make_attempt(abstained=True)],
        answer=None,
        accepted=False,
        action=Action.ALLOW,
        abstain_reason="all tiers abstained",
        spec=FAIL_OPEN_SPEC,
    )
    assert audit_records([record], FAIL_OPEN_SPECS) == []


def test_audit_allow_without_acceptance_violates_for_defer_spec():
    # The same record shape under a defer spec is NOT the exception.
    record = make_record(
        "d1",
        attempts=[make_attempt(abstained=True)],
        answer=None,
        accepted=False,
        action=Action.ALLOW,
        abstain_reason="all tiers abstained",
    )
    violations = audit_records([record], SPECS)
    assert any("allow" in v and "not accepted" in v for v in violations)


def test_audit_flags_the_v01_demo_record_shape():
    # The exact shape the deleted demo mirror loop emitted (Grok catch
    # A2.1a): shadow mode, action "allow", accepted, no policy identity.
    # Under v0.1's audit this passed with 0 violations; now it must not.
    record = make_record(
        "d1",
        attempts=[make_attempt(answer=0.8)],
        answer=0.8,
        accepted=True,
        action=Action.ALLOW,
        mode=Mode.SHADOW,
        policy_hash=None,
    )
    violations = audit_records([record], SPECS)
    assert any("shadow" in v for v in violations)
    assert any("policy_hash is None" in v for v in violations)


# --- v0.2 A2 invariant (i), tightened after Grok's A2 audit -------------------

def test_audit_i_catches_active_allow_on_an_answer_without_policy():
    # The api-runner shape (p017/p019): active mode, action allow
    # riding on a produced answer, no policy identity. Invariant (h)
    # misses it when accepted=False; (i) gates the action itself.
    record = make_record(
        "d1",
        attempts=[make_attempt(answer=0.65)],
        answer=0.65,
        accepted=False,
        action=Action.ALLOW,
        policy_hash=None,
    )
    violations = audit_records([record], SPECS)
    assert any("policy_hash is None" in v for v in violations)


def test_audit_i_catches_block_without_hard_attempt_or_policy():
    record = make_record(
        "d1",
        attempts=[make_attempt(answer=0.65)],
        answer=0.65,
        accepted=False,
        action=Action.BLOCK,
        policy_hash=None,
    )
    violations = audit_records([record], SPECS)
    assert any("policy_hash is None" in v for v in violations)


def test_audit_i_policy_less_dispositions_are_clean():
    # POLICY_LESS_DISPOSITION_EXCEPTION: a policy-less cascade's
    # proposal (ask, not accepted, no policy identity at all) ...
    proposal = make_record(
        "d1",
        attempts=[make_attempt(answer=0.65)],
        answer=0.65,
        accepted=False,
        action=Action.ASK,
        policy_hash=None,
    )
    assert audit_records([proposal], SPECS) == []
    # ... and its answerless fallback record — under THIS spec
    # (fallback=defer) the disposition is ASK. (The BLOCK variant
    # belongs to a fail_closed spec; the PR11 adversarial pass showed
    # an answerless BLOCK under a defer spec is a forgery shape, and
    # tests/test_pr11_adversarial_regressions.py pins both sides.)
    fallback = make_record(
        "d2",
        attempts=[make_attempt(abstained=True)],
        answer=None,
        accepted=False,
        action=Action.ASK,
        abstain_reason="all tiers abstained",
        policy_hash=None,
    )
    assert audit_records([fallback], SPECS) == []
