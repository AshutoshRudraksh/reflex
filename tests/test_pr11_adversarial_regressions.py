"""Regression tests for the PR11 adversarial pass (7 survived findings).

Each test pins one defect the adversarial reviewer demonstrated with a
failing run (evidence: files/v02-build-2026-12-18/pr11-a2/adversarial/).
The semantics table itself survived: reject->hard, invalid+hard,
abstain-after-rejection, unknown tiers, score=None, and six genuine
production record shapes all behaved (8 probes dropped).
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from reflex.core.backend import BackendResult
from reflex.core.cascade import Cascade
from reflex.core.policy import Policy
from reflex.core.records import DecisionRecord, TierAttempt
from reflex.core.spec import Action, DecisionSpec, Mode
from reflex.eval.runner import run_case
from reflex.observability import AuditLog, audit_records

SPEC = DecisionSpec(
    id="s", version="1", type="score", range=(0.0, 1.0),
    mode="active", tiers=["t1"],
)
SPECS = {SPEC.id: SPEC}


def _attempt(answer, hard=False, rejected=False, abstained=False):
    return TierAttempt(
        attempt_id="a1", tier="t1", backend_name="b", backend_version="1",
        answer=answer, abstained=abstained, hard=hard, rejected=rejected,
        latency_ms=1.0, cost_estimate=0.0,
    )


def _record(**kw):
    base = dict(
        decision_id="d1", timestamp="2026-12-19T00:00:00Z",
        spec_id=SPEC.id, spec_version="1", spec_hash=SPEC.content_hash(),
        state_hash="h", feature_manifest=[], attempts=[], answer=None,
        accepted=False, action=None, mode=Mode.ACTIVE,
        total_latency_ms=1.0, total_cost=0.0,
    )
    base.update(kw)
    return DecisionRecord(**base)


# Finding 1: invariant (b) counted a rejected attempt as the producer
# of an accepted record.
def test_audit_rejected_attempt_cannot_produce_an_acceptance():
    rec = _record(
        attempts=[_attempt(0.9, rejected=True)], answer=0.9,
        accepted=True, action=Action.ALLOW, policy_hash="ph",
    )
    violations = audit_records([rec], SPECS)
    assert any("accepted" in v for v in violations)


# Finding 2: the hard exception was satisfied by ANY hard attempt,
# even one that produced a different answer.
def test_audit_hard_exception_scoped_to_the_answer_attempt():
    rec = _record(
        attempts=[_attempt("no", hard=True), _attempt(0.9)],
        answer=0.9, accepted=True, action=Action.ALLOW, policy_hash=None,
    )
    violations = audit_records([rec], SPECS)
    assert any("policy_hash is None" in v for v in violations)


# Finding 3: a policy-less BLOCK on a defer spec is not a disposition
# the cascade can produce; the exception must check the fallback.
def test_audit_policyless_block_on_defer_spec_is_a_violation():
    rec = _record(
        attempts=[_attempt(None, abstained=True)], answer=None,
        accepted=False, action=Action.BLOCK,
        abstain_reason="all tiers abstained",
    )
    violations = audit_records([rec], SPECS)
    assert any("policy_hash is None" in v for v in violations)


def test_audit_policyless_block_on_fail_closed_spec_is_clean():
    fc = DecisionSpec(
        id="fc", version="1", type="score", range=(0.0, 1.0),
        mode="active", fallback="fail_closed", tiers=["t1"],
    )
    rec = _record(
        spec_id=fc.id, spec_hash=fc.content_hash(),
        attempts=[_attempt(None, abstained=True)], answer=None,
        accepted=False, action=Action.BLOCK,
        abstain_reason="all tiers abstained",
    )
    assert audit_records([rec], {fc.id: fc}) == []


# Finding 4: the eval adapter accepted everything when the accept
# config was missing/empty/mis-keyed.
class _Backend:
    name = "b"
    version = "1"
    tier = "t1"

    def decide(self, spec, state, deadline_ms):
        return BackendResult(
            backend_name="b", backend_version="1",
            answer="no", score=1.0,
        )


def _choice_spec():
    return DecisionSpec(
        id="c", version="1", type="choice", options=["yes", "no"],
        mode="active", tiers=["t1"],
    )


@pytest.mark.parametrize("accept_config", [{}, {"c": {}}, {"c": {"accept_answer": ["no"]}}, {"other": {"accept_answers": ["no"]}}])
def test_eval_adapter_rejects_without_an_accept_rule(accept_config):
    out = run_case(_choice_spec(), {}, {"t1": _Backend()}, accept_config)
    assert out.accepted is False
    assert out.action is Action.ASK


def test_eval_adapter_min_score_precedence_preserved():
    spec = DecisionSpec(
        id="s2", version="1", type="score", range=(0.0, 1.0),
        mode="active", tiers=["t1"],
    )

    class ScoreBackend:
        name = "b"
        version = "1"
        tier = "t1"

        def decide(self, spec, state, deadline_ms):
            return BackendResult(
                backend_name="b", backend_version="1", answer=0.01, score=0.01
            )

    out = run_case(spec, {}, {"t1": ScoreBackend()},
                   {"s2": {"accept_min_score": 0.99, "accept_answers": [0.01]}})
    assert out.accepted is False  # the type-matching (score) rule wins


def test_eval_adapter_mismatched_key_fails_closed():
    # A choice spec carrying only accept_min_score: Policy acceptance
    # is type-branched and cannot honor a score rule on a choice spec.
    # The v0.1 reference applied it via the backend score; the adapter
    # must NOT degrade to accept-all — it accepts nothing.
    out = run_case(_choice_spec(), {}, {"t1": _Backend()},
                   {"c": {"accept_min_score": 0.99}})
    assert out.accepted is False
    assert out.action is Action.ASK


# Finding 5: a raw-string action crashed the audit instead of being
# reported by it.
def test_audit_reports_raw_string_action_instead_of_crashing(tmp_path):
    rec = _record(
        attempts=[_attempt(0.9)], answer=0.9, accepted=False,
        mode="shadow",
    ).model_copy(update={"action": "allow"})
    violations = audit_records([rec], SPECS)
    assert any("shadow" in v for v in violations)
    log = AuditLog(tmp_path / "a.jsonl")
    log.emit(rec)  # must not raise
    assert AuditLog.read(tmp_path / "a.jsonl")[0]["action"] == "allow"


# Finding 6: the idempotency cache served another tenant's record for
# the same key with a different state.
class _Echo:
    name = "b"
    version = "1"
    tier = "t1"

    def decide(self, spec, state, deadline_ms):
        return BackendResult(
            backend_name="b", backend_version="1",
            answer=state["v"], score=1.0,
        )


def test_idempotency_key_conflict_reevaluates():
    spec = DecisionSpec(
        id="e", version="1", type="score", range=(0.0, 1.0),
        mode="active", tiers=["t1"],
    )
    cascade = Cascade(spec, None, {"t1": _Echo()})
    first = cascade.evaluate({"v": 0.5}, tenant="A", idempotency_key="k")
    conflict = cascade.evaluate({"v": 0.9}, tenant="B", idempotency_key="k")
    assert conflict.answer == 0.9
    assert conflict.tenant == "B"
    replay = cascade.evaluate({"v": 0.5}, tenant="A", idempotency_key="k")
    assert replay.decision_id == first.decision_id  # true replay still cached


# Finding 7: duplicate tiers made the cascade escalate to itself.
def test_duplicate_tiers_rejected_by_the_contract():
    with pytest.raises(ValidationError):
        DecisionSpec(
            id="d", version="1", type="score", range=(0.0, 1.0),
            tiers=["t1", "t1"],
        )
