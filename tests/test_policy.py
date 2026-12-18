import pytest
from pydantic import ValidationError

from reflex.core.policy import Policy
from reflex.core.spec import Action, DecisionSpec


def score_spec(**kw):
    base = dict(id="s", version="1", type="score", range=(0.0, 1.0))
    base.update(kw)
    return DecisionSpec(**base)


def choice_spec(**kw):
    base = dict(id="c", version="1", type="choice", options=["yes", "no"])
    base.update(kw)
    return DecisionSpec(**base)


def bool_spec(**kw):
    base = dict(id="b", version="1", type="boolean")
    base.update(kw)
    return DecisionSpec(**base)


def policy(**kw):
    base = dict(id="p", version="1", spec_id="s")
    base.update(kw)
    return Policy(**base)


def test_policy_hash_stable_and_content_addressed():
    assert policy().content_hash() == policy().content_hash()
    assert policy().content_hash() != policy(accept_min_score=0.5).content_hash()


def test_policy_is_frozen():
    with pytest.raises(ValidationError):
        policy().support = 10


def test_score_threshold_accept_and_reject():
    p = policy(accept_min_score=0.8)
    spec = score_spec()
    assert p.accepts(spec, 0.9, 0.9) is True
    assert p.accepts(spec, 0.5, 0.5) is False
    assert p.accepts(spec, 0.8, 0.8) is True  # boundary is inclusive


def test_score_no_threshold_accepts_any_valid():
    p = policy()
    assert p.accepts(score_spec(), 0.1, 0.1) is True


def test_score_threshold_falls_back_to_answer_when_no_score():
    p = policy(accept_min_score=0.8)
    assert p.accepts(score_spec(), 0.9, None) is True
    assert p.accepts(score_spec(), 0.2, None) is False


def test_choice_accept_answers():
    p = policy(spec_id="c", accept_answers=["yes"])
    spec = choice_spec()
    assert p.accepts(spec, "yes", 1.0) is True
    assert p.accepts(spec, "no", 1.0) is False


def test_choice_no_list_accepts_any_valid():
    p = policy(spec_id="c")
    assert p.accepts(choice_spec(), "no", 1.0) is True


def test_boolean_accept_answers():
    p = policy(spec_id="b", accept_answers=[True])
    spec = bool_spec()
    assert p.accepts(spec, True, 1.0) is True
    assert p.accepts(spec, False, 1.0) is False


def test_high_consequence_requires_min_support_met():
    spec = score_spec(consequence_class="high")
    assert policy(accept_min_score=0.1).accepts(spec, 0.99, 0.99) is False
    assert (
        policy(accept_min_score=0.1, min_support_met=True, support=100).accepts(
            spec, 0.99, 0.99
        )
        is True
    )


def test_low_consequence_not_gated_by_support():
    assert policy().accepts(score_spec(consequence_class="low"), 0.5, 0.5) is True


def test_action_on_accept_defaults_allow():
    assert policy().action_on_accept is Action.ALLOW
