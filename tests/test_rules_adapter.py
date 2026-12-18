from reflex.adapters.rules import RulesBackend
from reflex.core.spec import DecisionSpec

SPEC = DecisionSpec(
    id="job.relevance", version="1.0.0", type="score", range=(0.0, 1.0),
    tiers=["rules"],
)
RULES = [
    {"name": "bad-location", "field": "location", "op": "not_in",
     "value": ["NYC", "SF", "Remote"], "answer": 0.0, "hard": True,
     "reason": "location outside allowed set"},
    {"name": "exact-family", "field": "family", "op": "eq",
     "value": "swe", "answer": 0.9, "reason": "core family"},
]


def test_matching_rule_decides():
    r = RulesBackend(RULES).decide(SPEC, {"location": "NYC", "family": "swe"}, 1000)
    assert not r.abstained and r.answer == 0.9


def test_hard_rule_marks_metadata():
    r = RulesBackend(RULES).decide(SPEC, {"location": "Austin"}, 1000)
    assert r.answer == 0.0 and r.metadata["hard"] is True


def test_no_match_abstains():
    r = RulesBackend(RULES).decide(SPEC, {"location": "NYC", "family": "pm"}, 1000)
    assert r.abstained and r.abstain_reason == "no rule matched"
