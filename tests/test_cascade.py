import pytest

from reflex.adapters.rules import RulesBackend
from reflex.core.backend import BackendResult
from reflex.core.cascade import Cascade
from reflex.core.policy import Policy
from reflex.core.spec import Action, DecisionSpec
from reflex.core.validation import validate_answer


class FakeBackend:
    """Small scripted backend: returns one fixed result, records its calls."""

    def __init__(self, tier, result, name=None):
        self.tier = tier
        self.name = name or f"fake-{tier}"
        self.version = "0.1.0"
        self._result = result
        self.calls = []

    def decide(self, spec, state, deadline_ms):
        self.calls.append((state, deadline_ms))
        # Re-stamp identity so attempts carry this backend's name/version.
        return self._result.model_copy(
            update={"backend_name": self.name, "backend_version": self.version}
        )


def result(answer=None, score=1.0, abstained=False, reason=None, hard=False,
           latency_ms=5.0, cost=0.01):
    return BackendResult(
        backend_name="placeholder",
        backend_version="0",
        answer=answer,
        score=score,
        abstained=abstained,
        abstain_reason=reason,
        latency_ms=latency_ms,
        cost_estimate=cost,
        metadata={"hard": True} if hard else {},
    )


def abstain(reason="not sure"):
    return result(abstained=True, reason=reason, score=None)


def choice_spec(**kw):
    base = dict(
        id="c", version="1", type="choice", options=["yes", "no"],
        mode="active", tiers=["t1", "t2"],
    )
    base.update(kw)
    return DecisionSpec(**base)


def score_spec(**kw):
    base = dict(
        id="s", version="1", type="score", range=(0.0, 1.0),
        mode="active", tiers=["t1", "t2"],
    )
    base.update(kw)
    return DecisionSpec(**base)


def accept_all_policy(**kw):
    base = dict(id="p", version="1", spec_id="c")
    base.update(kw)
    return Policy(**base)


# --- ordering / cheapest-stop -------------------------------------------------

def test_rules_first_cheapest_stop():
    spec = choice_spec(tiers=["rules", "t2"])
    rules = RulesBackend(
        [{"field": "banned", "op": "eq", "value": True, "answer": "no"}]
    )
    expensive = FakeBackend("t2", result(answer="yes"))
    rec = Cascade(spec, accept_all_policy(), {"rules": rules, "t2": expensive}).evaluate(
        {"banned": True}
    )
    assert rec.answer == "no"
    assert rec.accepted is True
    assert expensive.calls == []  # stopped at the first (cheapest) tier
    assert len(rec.attempts) == 1


def test_first_valid_stops_even_when_policy_rejects():
    # REWRITTEN in v0.2 (PR11, A2): the v0.1 body asserted that a policy
    # rejection stops the cascade at the first valid answer ("no
    # escalation"). That stop-at-first-valid rule is the defect A2
    # removes (research lane 4): a valid-but-rejected answer now
    # escalates. The replacement assertions pin the new semantics on
    # the same fixture.
    spec = score_spec()
    t1 = FakeBackend("t1", result(answer=0.4, score=0.4))
    t2 = FakeBackend("t2", result(answer=0.99, score=0.99))
    pol = Policy(id="p", version="1", spec_id="s", accept_min_score=0.8)
    rec = Cascade(spec, pol, {"t1": t1, "t2": t2}).evaluate({})
    assert t2.calls != []  # rejection escalated to the next tier
    assert rec.attempts[0].rejected is True
    assert rec.answer == 0.99  # the later, accepted answer wins
    assert rec.accepted is True


# --- escalation ----------------------------------------------------------------

def test_escalation_on_abstain():
    spec = choice_spec()
    t1 = FakeBackend("t1", abstain("no idea"))
    t2 = FakeBackend("t2", result(answer="yes"))
    rec = Cascade(spec, accept_all_policy(), {"t1": t1, "t2": t2}).evaluate({})
    assert rec.answer == "yes"
    assert rec.accepted is True
    assert rec.action is Action.ALLOW
    assert len(rec.attempts) == 2
    assert rec.attempts[0].abstained is True


def test_missing_backend_is_skipped_with_no_attempt():
    spec = choice_spec()
    t2 = FakeBackend("t2", result(answer="yes"))
    rec = Cascade(spec, accept_all_policy(), {"t2": t2}).evaluate({})
    assert rec.answer == "yes"
    assert len(rec.attempts) == 1
    assert rec.attempts[0].tier == "t2"


def test_invalid_output_escalates_and_is_marked_invalid():
    spec = choice_spec()
    t1 = FakeBackend("t1", result(answer="maybe"))  # not in options
    t2 = FakeBackend("t2", result(answer="no"))
    rec = Cascade(spec, accept_all_policy(), {"t1": t1, "t2": t2}).evaluate({})
    assert rec.answer == "no"
    assert rec.attempts[0].invalid is True
    assert rec.attempts[0].invalid_reason
    assert rec.attempts[1].invalid is False


# --- hard rules ------------------------------------------------------------------

def test_hard_rule_blocks_even_with_no_policy():
    spec = choice_spec(tiers=["t1"])
    t1 = FakeBackend("t1", result(answer="no", hard=True))
    rec = Cascade(spec, None, {"t1": t1}).evaluate({})
    assert rec.action is Action.BLOCK
    assert rec.accepted is True
    assert rec.answer == "no"


def test_hard_rules_backend_blocks():
    spec = choice_spec(tiers=["rules"])
    rules = RulesBackend(
        [{"field": "banned", "op": "eq", "value": True, "answer": "no", "hard": True}]
    )
    rec = Cascade(spec, None, {"rules": rules}).evaluate({"banned": True})
    assert rec.action is Action.BLOCK
    assert rec.accepted is True


# --- policy acceptance -----------------------------------------------------------

def test_policy_threshold_accept_and_reject_score():
    pol = Policy(id="p", version="1", spec_id="s", accept_min_score=0.8)
    hi = Cascade(score_spec(tiers=["t1"]), pol,
                 {"t1": FakeBackend("t1", result(answer=0.9, score=0.9))}).evaluate({})
    assert hi.accepted is True and hi.action is Action.ALLOW
    lo = Cascade(score_spec(tiers=["t1"]), pol,
                 {"t1": FakeBackend("t1", result(answer=0.3, score=0.3))}).evaluate({})
    assert lo.accepted is False and lo.action is Action.ASK and lo.answer == 0.3


def test_policy_choice_accept_answers():
    pol = Policy(id="p", version="1", spec_id="c", accept_answers=["yes"])
    yes = Cascade(choice_spec(tiers=["t1"]), pol,
                  {"t1": FakeBackend("t1", result(answer="yes"))}).evaluate({})
    assert yes.accepted is True
    no = Cascade(choice_spec(tiers=["t1"]), pol,
                 {"t1": FakeBackend("t1", result(answer="no"))}).evaluate({})
    assert no.accepted is False


def test_policy_action_on_accept_is_used():
    pol = accept_all_policy(action_on_accept="ask")
    rec = Cascade(choice_spec(tiers=["t1"]), pol,
                  {"t1": FakeBackend("t1", result(answer="yes"))}).evaluate({})
    assert rec.accepted is True and rec.action is Action.ASK


def test_no_policy_cold_start_never_accepts():
    spec = choice_spec(tiers=["t1", "t2"])
    t2 = FakeBackend("t2", result(answer="yes"))
    rec = Cascade(spec, None, {"t1": FakeBackend("t1", result(answer="yes")),
                               "t2": t2}).evaluate({})
    assert rec.accepted is False
    assert rec.answer == "yes"  # proposed answer still recorded
    assert rec.action is Action.ASK
    assert rec.policy_id is None and rec.policy_hash is None
    assert t2.calls == []  # stops at first valid answer


# --- shadow ------------------------------------------------------------------------

def test_shadow_sets_action_none_but_acceptance_computed():
    spec = choice_spec(mode="shadow", tiers=["t1"])
    rec = Cascade(spec, accept_all_policy(),
                  {"t1": FakeBackend("t1", result(answer="yes"))}).evaluate({})
    assert rec.action is None
    assert rec.accepted is True
    assert rec.answer == "yes"


def test_shadow_fallback_also_has_no_action():
    spec = choice_spec(mode="shadow", tiers=["t1"], fallback="fail_closed")
    rec = Cascade(spec, accept_all_policy(),
                  {"t1": FakeBackend("t1", abstain())}).evaluate({})
    assert rec.action is None
    assert rec.accepted is False


# --- fallbacks (no valid answer) -----------------------------------------------------

def _all_abstain_spec(fallback):
    return choice_spec(tiers=["t1"], fallback=fallback)


def test_fallback_defer_asks():
    rec = Cascade(_all_abstain_spec("defer"), accept_all_policy(),
                  {"t1": FakeBackend("t1", abstain("unsure"))}).evaluate({})
    assert rec.action is Action.ASK
    assert rec.accepted is False
    assert rec.answer is None
    assert rec.abstain_reason == "unsure"


def test_fallback_fail_closed_blocks():
    rec = Cascade(_all_abstain_spec("fail_closed"), accept_all_policy(),
                  {"t1": FakeBackend("t1", abstain())}).evaluate({})
    assert rec.action is Action.BLOCK
    assert rec.accepted is False


def test_fallback_fail_open_allows_without_answer():
    rec = Cascade(_all_abstain_spec("fail_open"), accept_all_policy(),
                  {"t1": FakeBackend("t1", abstain())}).evaluate({})
    assert rec.action is Action.ALLOW
    assert rec.accepted is False
    assert rec.answer is None


def test_fallback_when_all_invalid():
    spec = choice_spec(tiers=["t1"], fallback="defer")
    rec = Cascade(spec, accept_all_policy(),
                  {"t1": FakeBackend("t1", result(answer="bogus"))}).evaluate({})
    assert rec.action is Action.ASK
    assert rec.attempts[0].invalid is True


def test_no_backends_at_all_uses_default_reason():
    rec = Cascade(choice_spec(), accept_all_policy(), {}).evaluate({})
    assert rec.action is Action.ASK
    assert rec.abstain_reason == "all tiers abstained"
    assert rec.attempts == []


# --- record bookkeeping -----------------------------------------------------------------

def test_record_fields_and_totals():
    spec = choice_spec(field_permissions={"t1": ["a"], "t2": ["b", "a"]})
    t1 = FakeBackend("t1", abstain(), )
    t1._result = t1._result.model_copy(update={"latency_ms": 3.0, "cost_estimate": 0.02})
    t2 = FakeBackend("t2", result(answer="yes", latency_ms=7.0, cost=0.03))
    pol = accept_all_policy()
    rec = Cascade(spec, pol, {"t1": t1, "t2": t2}).evaluate(
        {"a": 1, "b": 2, "secret": 3}, tenant="acme", decision_id="d-1"
    )
    assert rec.decision_id == "d-1"
    assert rec.tenant == "acme"
    assert rec.spec_hash == spec.content_hash()
    assert rec.policy_hash == pol.content_hash()
    assert rec.feature_manifest == ["a", "b"]  # union of permitted fields, sorted
    assert rec.total_latency_ms == 10.0
    assert rec.total_cost == pytest.approx(0.05)
    assert rec.risk_estimate is None
    assert t1.calls[0][0] == {"a": 1}  # tier saw only its permitted fields
    validate_answer(spec, rec.answer)  # accepted answer is valid (no raise)


def test_idempotency_returns_identical_record():
    spec = choice_spec(tiers=["t1"])
    backend = FakeBackend("t1", result(answer="yes"))
    cascade = Cascade(spec, accept_all_policy(), {"t1": backend})
    first = cascade.evaluate({}, idempotency_key="k-1")
    second = cascade.evaluate({}, idempotency_key="k-1")
    assert second is first
    assert second.decision_id == first.decision_id
    assert len(backend.calls) == 1  # backend not re-run
    third = cascade.evaluate({}, idempotency_key="k-2")
    assert third.decision_id != first.decision_id
