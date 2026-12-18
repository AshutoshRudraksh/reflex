import pytest

from reflex.core.spec import DecisionSpec
from reflex.core.validation import InvalidAnswer, validate_answer

CHOICE = DecisionSpec(id="c", version="1", type="choice", options=["a", "b"])
SCORE = DecisionSpec(id="s", version="1", type="score", range=(0.0, 1.0))
BOOL = DecisionSpec(id="b", version="1", type="boolean")


def test_choice_membership():
    validate_answer(CHOICE, "a")
    with pytest.raises(InvalidAnswer):
        validate_answer(CHOICE, "zzz")


def test_score_range_and_type():
    validate_answer(SCORE, 0.5)
    with pytest.raises(InvalidAnswer):
        validate_answer(SCORE, 1.5)
    with pytest.raises(InvalidAnswer):
        validate_answer(SCORE, True)  # bool is not a score


def test_boolean_strict():
    validate_answer(BOOL, False)
    with pytest.raises(InvalidAnswer):
        validate_answer(BOOL, "yes")
