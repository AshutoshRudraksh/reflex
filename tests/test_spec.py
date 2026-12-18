import pytest
from pydantic import ValidationError

from reflex.core.spec import DecisionSpec, DecisionType


def score_spec(**kw):
    base = dict(id="job.relevance", version="1.0.0", type="score", range=(0.0, 1.0))
    base.update(kw)
    return DecisionSpec(**base)


def test_hash_is_stable_and_content_addressed():
    a, b = score_spec(), score_spec()
    assert a.content_hash() == b.content_hash()
    assert a.content_hash() != score_spec(risk_target=0.01).content_hash()


def test_spec_is_immutable():
    with pytest.raises(ValidationError):
        score_spec().risk_target = 0.5


def test_choice_requires_options():
    with pytest.raises(ValidationError):
        DecisionSpec(id="x", version="1", type="choice")


def test_score_requires_ordered_range():
    with pytest.raises(ValidationError):
        DecisionSpec(id="x", version="1", type="score", range=(1.0, 0.0))


def test_project_state_minimizes_fields():
    spec = score_spec(field_permissions={"s1": ["title"]})
    state = {"title": "Eng", "salary": 5, "notes": "secret"}
    assert spec.project_state("s1", state) == {"title": "Eng"}
    assert spec.project_state("rules", state) == state  # unlisted tier: all fields
