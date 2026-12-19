"""Tests for v0.2 A2: one cascade semantics (PR11).

The reference semantics table (design doc S3 as amended by A2). Tiers
run in spec order; a missing backend is skipped without an attempt.

  tier outcome        | effect
  --------------------+------------------------------------------------
  abstain             | attempt recorded; escalate
  invalid             | attempt recorded (invalid=True); escalate
  valid + hard        | attempt recorded (hard=True); TERMINAL:
                      |   accepted=True, action=BLOCK
  valid, no policy    | attempt recorded; TERMINAL (cold start):
                      |   accepted=False, action=ASK, answer proposed
  valid + accepted    | attempt recorded; TERMINAL: accepted=True,
                      |   action = the answer itself when a choice
                      |   answer names an action, else the policy's
                      |   action_on_accept
  valid + rejected    | attempt recorded (rejected=True); the answer
                      |   is remembered as the latest proposal;
                      |   ESCALATE (v0.2 A2 — v0.1 stopped here)
  --------------------+------------------------------------------------
  tiers exhausted, at least one proposal:
                      |   accepted=False, action=ASK, answer = the
                      |   LAST proposal
  tiers exhausted, no proposal:
                      |   accepted=False, answer=None, action from
                      |   the spec fallback (defer=ASK, fail_closed=
                      |   BLOCK, fail_open=ALLOW)

  Shadow mode computes identically; the record's action is None.

The property tests below implement this table a second time, as an
independent reference, and compare the production Cascade against it
over generated backend-outcome sequences, in active and shadow modes.
"""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from reflex.core.backend import BackendResult
from reflex.core.cascade import Cascade
from reflex.core.policy import Policy
from reflex.core.spec import Action, DecisionSpec, Fallback, Mode

BEHAVIORS = ["abstain", "invalid", "hard", "valid"]


class ScriptedBackend:
    def __init__(self, tier, behavior, answer, calls):
        self.tier = tier
        self.name = f"scripted-{tier}"
        self.version = "0.1.0"
        self._behavior = behavior
        self._answer = answer
        self._calls = calls

    def decide(self, spec, state, deadline_ms):
        self._calls.append(self.tier)
        if self._behavior == "abstain":
            return BackendResult(
                backend_name=self.name, backend_version=self.version,
                abstained=True, abstain_reason="scripted abstention",
            )
        if self._behavior == "invalid":
            return BackendResult(
                backend_name=self.name, backend_version=self.version,
                answer="not-an-option", score=1.0,
            )
        return BackendResult(
            backend_name=self.name, backend_version=self.version,
            answer=self._answer, score=1.0,
            metadata={"hard": True} if self._behavior == "hard" else {},
        )


def reference(behaviors, answers, policy_kind, mode, fallback="defer"):
    """The semantics table, implemented independently of Cascade.

    Returns (answer, accepted, action, n_attempts, tiers_called).
    policy_kind: None (no policy) or a frozenset of accepted answers.
    """
    attempts = 0
    called = 0
    proposal = None
    for behavior, answer in zip(behaviors, answers):
        called += 1
        if behavior in ("abstain", "invalid"):
            attempts += 1
            continue
        attempts += 1
        if behavior == "hard":
            return answer, True, (None if mode == "shadow" else Action.BLOCK), attempts, called
        if policy_kind is None:
            return answer, False, (None if mode == "shadow" else Action.ASK), attempts, called
        if answer in policy_kind:
            action = Action(answer) if answer in ("allow", "ask", "block") else Action.ALLOW
            return answer, True, (None if mode == "shadow" else action), attempts, called
        proposal = answer  # rejected: remember and escalate
    if proposal is not None:
        return proposal, False, (None if mode == "shadow" else Action.ASK), attempts, called
    action = {"defer": Action.ASK, "fail_closed": Action.BLOCK, "fail_open": Action.ALLOW}[fallback]
    return None, False, (None if mode == "shadow" else action), attempts, called


def _run_case(behaviors, answers, policy_kind, mode):
    tiers = [f"t{i}" for i in range(len(behaviors))]
    spec = DecisionSpec(
        id="sem", version="1", type="choice", options=["yes", "no", "allow", "ask", "block"],
        mode=mode, fallback="defer", tiers=tiers,
    )
    policy = None
    if policy_kind is not None:
        policy = Policy(
            id="p", version="1", spec_id="sem",
            accept_answers=sorted(policy_kind), support=100,
            min_support_met=True, fit_set_hash="semantics",
        )
    calls: list[str] = []
    backends = {
        tier: ScriptedBackend(tier, b, a, calls)
        for tier, b, a in zip(tiers, behaviors, answers)
    }
    rec = Cascade(spec, policy, backends).evaluate({})
    return rec, calls


@settings(max_examples=500, deadline=None)
@given(
    pairs=st.lists(
        st.tuples(
            st.sampled_from(BEHAVIORS),
            st.sampled_from(["yes", "no", "allow", "ask", "block"]),
        ),
        min_size=1, max_size=4,
    ),
    policy_kind=st.sampled_from(
        [None, frozenset(), frozenset({"yes"}), frozenset({"no"}),
         frozenset({"allow", "ask", "block"}), frozenset({"yes", "no"})]
    ),
    mode=st.sampled_from(["active", "shadow"]),
)
def test_cascade_matches_reference_semantics(pairs, policy_kind, mode):
    behaviors = [b for b, _ in pairs]
    answers = [a for _, a in pairs]
    rec, calls = _run_case(behaviors, answers, policy_kind, mode)
    exp_answer, exp_accepted, exp_action, exp_attempts, exp_called = reference(
        behaviors, answers, policy_kind, mode
    )
    assert rec.answer == exp_answer
    assert rec.accepted is exp_accepted
    assert rec.action == exp_action
    assert len(rec.attempts) == exp_attempts
    assert len(calls) == exp_called
    # Record-shape invariants of the unified semantics:
    if rec.mode == Mode.SHADOW:
        assert rec.action is None
    if rec.accepted:
        # Acceptance always traces to a policy or a hard terminal answer.
        assert rec.policy_hash is not None or any(a.hard for a in rec.attempts)
    rejected = [a for a in rec.attempts if a.rejected]
    if rec.accepted:
        assert not rejected or rejected[-1] is not rec.attempts[-1]


# --- Targeted unit tests for the A2 changes -----------------------------------

from reflex.core.backend import BackendResult as _BR  # noqa: E402


class _Fixed:
    def __init__(self, tier, result):
        self.tier = tier
        self.name = f"fixed-{tier}"
        self.version = "0.1.0"
        self._result = result
        self.calls = 0

    def decide(self, spec, state, deadline_ms):
        self.calls += 1
        return self._result


def _res(answer, score=1.0, hard=False):
    return _BR(
        backend_name="x", backend_version="0",
        answer=answer, score=score,
        metadata={"hard": True} if hard else {},
    )


def _choice_spec(mode="active", tiers=("t1", "t2")):
    return DecisionSpec(
        id="c", version="1", type="choice", options=["yes", "no"],
        mode=mode, tiers=list(tiers),
    )


def test_rejection_escalates_to_next_tier():
    spec = _choice_spec()
    t1 = _Fixed("t1", _res("no"))
    t2 = _Fixed("t2", _res("yes"))
    pol = Policy(id="p", version="1", spec_id="c", accept_answers=["yes"])
    rec = Cascade(spec, pol, {"t1": t1, "t2": t2}).evaluate({})
    assert t2.calls == 1  # v0.1 stopped at t1 and never consulted t2
    assert rec.answer == "yes"
    assert rec.accepted is True
    assert rec.action is Action.ALLOW
    assert rec.attempts[0].rejected is True
    assert rec.attempts[1].rejected is False


def test_all_rejected_asks_with_last_proposal():
    spec = _choice_spec()
    t1 = _Fixed("t1", _res("no"))
    t2 = _Fixed("t2", _res("no"))
    pol = Policy(id="p", version="1", spec_id="c", accept_answers=["yes"])
    rec = Cascade(spec, pol, {"t1": t1, "t2": t2}).evaluate({})
    assert rec.accepted is False
    assert rec.action is Action.ASK
    assert rec.answer == "no"  # the last proposal is recorded
    assert all(a.rejected for a in rec.attempts)


def test_rejection_then_hard_still_blocks():
    spec = _choice_spec()
    t1 = _Fixed("t1", _res("no"))
    t2 = _Fixed("t2", _res("no", hard=True))
    pol = Policy(id="p", version="1", spec_id="c", accept_answers=["yes"])
    rec = Cascade(spec, pol, {"t1": t1, "t2": t2}).evaluate({})
    assert rec.action is Action.BLOCK
    assert rec.accepted is True
    assert rec.attempts[1].hard is True


def test_score_rejection_escalates():
    spec = DecisionSpec(
        id="s", version="1", type="score", range=(0.0, 1.0),
        mode="active", tiers=["t1", "t2"],
    )
    t1 = _Fixed("t1", _res(0.3, score=0.3))
    t2 = _Fixed("t2", _res(0.9, score=0.9))
    pol = Policy(id="p", version="1", spec_id="s", accept_min_score=0.8)
    rec = Cascade(spec, pol, {"t1": t1, "t2": t2}).evaluate({})
    assert rec.answer == 0.9
    assert rec.accepted is True


def test_action_named_choice_answer_maps_to_itself():
    # The access.review unification (v0.1 open item): an accepted choice
    # answer that names an action IS the action.
    spec = DecisionSpec(
        id="access.review", version="1", type="choice",
        options=["allow", "ask", "block"], mode="active", tiers=["t1"],
    )
    pol = Policy(
        id="p", version="1", spec_id="access.review",
        accept_answers=["allow", "ask", "block"],
    )
    for answer in ("allow", "ask", "block"):
        rec = Cascade(spec, pol, {"t1": _Fixed("t1", _res(answer))}).evaluate({})
        assert rec.accepted is True
        assert rec.action is Action(answer)


def test_shadow_rejection_escalates_and_never_acts():
    spec = _choice_spec(mode="shadow")
    t1 = _Fixed("t1", _res("no"))
    t2 = _Fixed("t2", _res("yes"))
    pol = Policy(id="p", version="1", spec_id="c", accept_answers=["yes"])
    rec = Cascade(spec, pol, {"t1": t1, "t2": t2}).evaluate({})
    assert rec.action is None
    assert rec.accepted is True
    assert rec.policy_hash == pol.content_hash()


def test_model_copy_shadow_spec_never_acts():
    # Regression (Grok A2 audit latent bug): a spec built via
    # model_copy carries mode as the raw string "shadow"; an identity
    # (`is`) comparison against Mode.SHADOW would miss it and let a
    # shadow record carry an action. The cascade compares with ==.
    spec = _choice_spec(mode="active").model_copy(update={"mode": "shadow"})
    pol = Policy(id="p", version="1", spec_id="c", accept_answers=["yes"])
    rec = Cascade(spec, pol, {"t1": _Fixed("t1", _res("yes"))}).evaluate({})
    assert rec.action is None
    assert rec.accepted is True


def test_shadow_hard_denial_records_no_action():
    # Grok A2 audit item 2: the demo mirror recorded 8 hard-rule
    # denials as action=allow in shadow mode. Through the production
    # cascade a shadow hard denial is accepted (hard terminal) with
    # NO action — and the audit's hard exception keeps it clean.
    from reflex.observability import audit_records

    spec = _choice_spec(mode="shadow", tiers=("t1",))
    rec = Cascade(spec, None, {"t1": _Fixed("t1", _res("no", hard=True))}).evaluate({})
    assert rec.action is None
    assert rec.accepted is True
    assert rec.attempts[0].hard is True
    assert audit_records([rec], {spec.id: spec}) == []
