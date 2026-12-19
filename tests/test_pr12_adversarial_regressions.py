"""Regression tests for the PR12 adversarial pass (7 survived findings).

Evidence: files/v02-build-2026-12-18/pr12-a3/adversarial/. Root cause
of F1–F4: the rules tier executed the new hard constraints with raw
Python comparisons/membership on unnormalized, untypechecked values,
while the PR's normalization lived only in the scorer tier.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "examples" / "job-watcher"))

from evaluate import fit_demo_policy  # noqa: E402
from local_backend import LocalScorerBackend, normalize  # noqa: E402
from spec import build_rules, build_spec  # noqa: E402

from reflex.adapters.rules import RulesBackend  # noqa: E402
from reflex.core.cascade import Cascade  # noqa: E402

SPEC = build_spec("shadow")
PROFILE = {
    "locations": ["Remote"],
    "skills": ["python"],
    "target_families": ["software engineer", "member of technical staff"],
    "salary_floor": 160000,
    "years_max": 5,
    "excluded_families": ["data engineer", "data scientist"],
}
BASE = {
    "id": "x", "title": "Software Engineer", "company": "Co",
    "location": "Remote", "description": "Build python services.",
    "family": "software engineer", "level": "mid", "skills": ["python"],
}


def _pipeline(posting, profile=PROFILE):
    backends = {
        "rules": RulesBackend(build_rules(profile)),
        "local": LocalScorerBackend(profile),
    }
    policy = fit_demo_policy(SPEC, backends)
    return Cascade(SPEC, policy, backends).evaluate(dict(posting))


def _score(posting, profile=PROFILE):
    return LocalScorerBackend(profile).decide(SPEC, dict(posting), 1000).answer


# F1: string-typed constraint values crashed the whole cascade.
def test_string_typed_values_never_crash_the_evaluation():
    rec = _pipeline(dict(BASE, salary_max="142000", years_min="8"))
    assert rec is not None  # a record exists; the rules simply don't fire
    profile = dict(PROFILE, salary_floor="160000")
    backends = {
        "rules": RulesBackend(build_rules(profile)),
        "local": LocalScorerBackend(profile),
    }
    rec = Cascade(SPEC, None, backends).evaluate(dict(BASE, salary_max=142000))
    assert rec is not None


# F2: the excluded-skill rule must see ordinary spellings of the
# category in the posting's skills list.
def test_excluded_skill_spellings_all_fire():
    for skills in (["Data"], ["data "], ["data engineering"], ["big data"], ["DATA"]):
        rec = _pipeline(dict(BASE, skills=skills))
        assert rec.answer == 0.0, skills


def test_excluded_skill_non_categories_do_not_fire():
    for skills in (["metadata"], ["database"], ["python", "spark"]):
        rec = _pipeline(dict(BASE, skills=skills))
        assert rec.answer != 0.0, skills


# F3: a string skills field must not degrade contains into substring.
def test_string_skills_field_does_not_substring_fire():
    rec = _pipeline(dict(BASE, skills="database administration"))
    assert rec.answer != 0.0


# F4: hyphenated excluded families still derive the category token.
def test_hyphenated_excluded_family_still_excludes():
    profile = dict(PROFILE, excluded_families=["Data-Engineer"])
    rec = _pipeline(dict(BASE, skills=["data"]), profile)
    assert rec.answer == 0.0


# F5: normalize() treats non-ASCII letters as word characters.
def test_normalize_is_unicode_aware():
    assert normalize("café") == "café"
    assert normalize("Full‑Stack") == "full stack"  # U+2011 hyphen
    assert normalize("data_engineering") == "data engineering"


# F6: a skill normalizing to one letter must not match inside words.
def test_single_letter_skill_needs_a_real_token():
    profile = dict(PROFILE, skills=["C++"])
    posting = dict(BASE, description="We build services for customers.")
    result = LocalScorerBackend(profile).decide(SPEC, posting, 1000)
    assert result.metadata["skills_matched"] == 0
    posting = dict(BASE, description="Deep experience in C and Rust.")
    result = LocalScorerBackend(profile).decide(SPEC, posting, 1000)
    assert result.metadata["skills_matched"] == 1


# F7: MTS rewordings with the structured family field declared must
# not re-cap the approved family.
def test_mts_rewordings_not_capped_when_family_declared():
    for title in (
        "Member of the Technical Staff",
        "Technical Staff Member",
        "Member of Technical Staff",
    ):
        posting = dict(BASE, title=title, family="member of technical staff")
        assert _score(posting) > 0.20, title


def test_genuine_staff_title_still_capped():
    posting = dict(BASE, title="Staff Software Engineer", family="software engineer")
    assert _score(posting) == 0.20
