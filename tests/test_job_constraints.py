"""Tests for v0.2 A3: structured constraints + normalized matching (PR12).

The job vertical's v0.1 scorer matched raw substrings and had no
fields for the user's actual constraints (salary floor, years band,
excluded families) — research lane 11 traced all 6 real-run misses to
those two causes. A3 adds:

- typed constraint fields, evaluated as HARD rules in the rules tier:
  profile ``salary_floor`` vs posting ``salary_max``; profile
  ``years_max`` vs posting ``years_min``; profile
  ``excluded_families`` vs posting ``family``. Typed fields are set at
  ingest; a posting without them is unconstrained on that axis (an
  unknown salary is not a below-floor salary).
- normalized matching in the local scorer: lowercase, hyphen /
  underscore / punctuation collapse, applied to titles, families and
  skills on both sides; family credit also from the posting's
  structured ``family`` field; approved-family phrases are stripped
  before the staff/principal cap so "Member of Technical Staff" (an
  approved family) is not capped as a Staff-level role; the blanket
  -0.10 "senior" title penalty is REMOVED (seniority is the years
  band's job now — Ashutosh's Dec 16, 2026 rule: years and skills are
  the gate, not title wording).

The frozen 18-posting suite in the proof folder is the
REGRESSION/ACCEPTANCE gate for these cases. It is not, and must never
be cited as, a selective-risk certification.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "job-watcher"


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, EXAMPLE / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


evaluate = _load("job_watcher_evaluate_a3", "evaluate.py")
local_backend = _load("job_watcher_local_a3", "local_backend.py")
example_spec = _load("job_watcher_spec_a3", "spec.py")

from reflex.adapters.rules import RulesBackend  # noqa: E402
from reflex.core.cascade import Cascade  # noqa: E402
from reflex.core.spec import DecisionSpec  # noqa: E402

PROFILE = {
    "locations": ["New York", "Remote"],
    "skills": ["python", "fastapi", "react", "typescript", "llm", "agents", "evaluation"],
    "target_families": [
        "software engineer", "applied ai", "ai engineer", "full stack",
        "forward deployed engineer", "founding engineer", "automation engineer",
        "member of technical staff",
    ],
    "salary_floor": 160000,
    "years_max": 5,
    "excluded_families": ["data engineer", "data scientist"],
}

SPEC = example_spec.build_spec("shadow")


def _score(posting, profile=PROFILE):
    backend = local_backend.LocalScorerBackend(profile)
    return backend.decide(SPEC, posting, 1000).answer


_PIPELINES: dict[int, tuple] = {}


def _pipeline(posting, profile=PROFILE):
    # The fitted demo policy depends only on (spec, backends), so it is
    # built once per profile and reused — the properties below call the
    # pipeline hundreds of times.
    key = id(profile)
    if key not in _PIPELINES:
        backends = {
            "rules": RulesBackend(example_spec.build_rules(profile)),
            "local": local_backend.LocalScorerBackend(profile),
        }
        _PIPELINES[key] = (evaluate.fit_demo_policy(SPEC, backends), backends)
    policy, backends = _PIPELINES[key]
    return Cascade(SPEC, policy, backends).evaluate(dict(posting))


BASE = {
    "title": "Software Engineer",
    "description": "Build python fastapi services with react and typescript.",
    "location": "New York",
    "family": "software engineer",
}


# --- The 6 real-run misses, as mechanism cases --------------------------------

REAL = json.loads(
    (ROOT.parent / "real-world-run-2026-12-18" / "postings.json").read_text(encoding="utf-8")
) if (ROOT.parent / "real-world-run-2026-12-18" / "postings.json").exists() else []
BY_ID = {p["id"]: p for p in REAL}
REAL_PROFILE = json.loads(
    (ROOT.parent / "real-world-run-2026-12-18" / "real_profile.json").read_text(encoding="utf-8")
) if (ROOT.parent / "real-world-run-2026-12-18" / "real_profile.json").exists() else None


def _real_profile_with_constraints():
    profile = dict(REAL_PROFILE)
    profile["target_families"] = list(REAL_PROFILE["target_families"]) + ["member of technical staff"]
    profile["salary_floor"] = 160000
    profile["years_max"] = 5
    profile["excluded_families"] = ["data engineer", "data scientist"]
    return profile


@pytest.mark.skipif(not REAL, reason="real-world run artifacts not present")
def test_simile_mts_is_not_staff_capped():
    # Miss 1: pre-cap subtotal was 0.70; the "staff" substring cap
    # crushed it to 0.20. MTS is an approved family.
    assert _score(BY_ID["r005"], _real_profile_with_constraints()) == pytest.approx(0.70)


@pytest.mark.skipif(not REAL, reason="real-world run artifacts not present")
def test_lyzr_family_credit_from_structured_field():
    # Miss 2: "Core Engineer" matches no family string, but the
    # posting's family field is "software engineer" (a target family).
    # No senior penalty anymore: 0.35 + 0.20 + 3/7*0.35 = 0.70.
    assert _score(BY_ID["r002"], _real_profile_with_constraints()) == pytest.approx(0.70)


@pytest.mark.skipif(not REAL, reason="real-world run artifacts not present")
def test_thumbtack_hyphenated_family_matches():
    # Miss 3: "Full-Stack" must match the "full stack" family after
    # normalization: 0.25 -> 0.60.
    assert _score(BY_ID["r012"], _real_profile_with_constraints()) == pytest.approx(0.60)


@pytest.mark.skipif(not REAL, reason="real-world run artifacts not present")
def test_rillet_senior_penalty_removed():
    # Miss 4 (partial): the -0.10 title penalty is gone, so Rillet is
    # 0.35 + 0.20 + 2/7*0.35 = 0.65. (The residual skill-list gap is
    # the T1 tier's job, not A3's — see PR12.md.)
    assert _score(BY_ID["r003"], _real_profile_with_constraints()) == pytest.approx(0.65)


@pytest.mark.skipif(not REAL, reason="real-world run artifacts not present")
def test_evolent_below_floor_is_hard_ruled():
    # Miss 5: salary band $132K-$142K tops out below the $160K floor.
    posting = dict(BY_ID["r014"])
    posting["salary_min"], posting["salary_max"] = 132000, 142000
    rec = _pipeline(posting, _real_profile_with_constraints())
    assert rec.answer == 0.0
    assert rec.attempts[0].hard is True


@pytest.mark.skipif(not REAL, reason="real-world run artifacts not present")
def test_factory_data_category_excluded_via_skills():
    # Miss 6: the family field says "software engineer" (passes), but
    # the posting lists "data" as a core skill and its stated
    # requirement is data engineering — the Dec 10, 2026 exclusion
    # decides.
    rec = _pipeline(dict(BY_ID["r017"]), _real_profile_with_constraints())
    assert rec.answer == 0.0
    assert any(a.hard for a in rec.attempts)


def test_excluded_skill_signal_does_not_overfire():
    # Controls: a data-PRODUCT title without the category in its
    # skills (the Rillet shape — a software role at a data-product
    # company) must not trip the rule; the same title with "data"
    # declared as a core skill must.
    product_role = dict(
        BASE, title="Software Engineer, Data Orchestration Engine",
        skills=["typescript", "postgresql", "aws"],
    )
    assert _pipeline(product_role).answer != 0.0
    data_role = dict(product_role, skills=["agents", "evaluation", "data"])
    assert _pipeline(data_role).answer == 0.0


# --- Constraint soundness ------------------------------------------------------

def test_salary_floor_rule_fires_only_below_floor():
    below = dict(BASE, salary_min=100000, salary_max=159999)
    at = dict(BASE, salary_min=100000, salary_max=160000)
    above = dict(BASE, salary_min=170000, salary_max=200000)
    unknown = dict(BASE)  # no typed salary: unconstrained
    assert _pipeline(below).answer == 0.0
    assert _pipeline(at).answer != 0.0
    assert _pipeline(above).answer != 0.0
    assert _pipeline(unknown).answer != 0.0


def test_years_band_rule():
    over = dict(BASE, years_min=8)
    at = dict(BASE, years_min=5)
    unknown = dict(BASE)
    assert _pipeline(over).answer == 0.0
    assert _pipeline(at).answer != 0.0
    assert _pipeline(unknown).answer != 0.0


def test_excluded_family_rule():
    excluded = dict(BASE, family="data engineer", title="Data Engineer")
    assert _pipeline(excluded).answer == 0.0
    assert _pipeline(dict(BASE)).answer != 0.0


def test_genuine_staff_and_principal_titles_still_capped():
    staff = dict(BASE, title="Staff Software Engineer")
    principal = dict(BASE, title="Principal Software Engineer")
    mts = dict(BASE, title="Member of Technical Staff", family="member of technical staff")
    assert _score(staff) <= 0.20
    assert _score(principal) <= 0.20
    assert _score(mts) > 0.20


# --- Properties ----------------------------------------------------------------

def _variant(text: str, swap_hyphens: bool, upper: bool, punct: bool) -> str:
    out = text.replace("-", " ") if swap_hyphens else text.replace(" ", "-")
    if upper:
        out = out.upper()
    if punct:
        out = out.replace(" ", ", ") + "."
    return out


@settings(max_examples=300, deadline=None)
@given(
    title=st.sampled_from([
        "Full-Stack Software Engineer", "Forward Deployed Engineer",
        "Member of Technical Staff", "Senior AI Engineer",
        "Founding Engineer, Applied AI", "Automation Engineer",
    ]),
    swap=st.booleans(), upper=st.booleans(), punct=st.booleans(),
)
def test_normalization_invariance(title, swap, upper, punct):
    posting = dict(BASE, title=title)
    variant = dict(BASE, title=_variant(title, swap, upper, punct))
    assert _score(posting) == _score(variant)


@settings(max_examples=300, deadline=None)
@given(
    salary_max=st.integers(min_value=0, max_value=400000),
    salary_min=st.integers(min_value=0, max_value=400000),
)
def test_salary_floor_step(salary_max, salary_min):
    # The floor is a step: below it the hard rule decides 0.0; at or
    # above it the constraint is silent. (Step = monotone: the answer
    # never decreases as salary_max grows — pinned pairwise below.)
    lo = min(salary_min, salary_max)
    posting = dict(BASE, salary_min=lo, salary_max=salary_max)
    rec = _pipeline(posting)
    if salary_max < PROFILE["salary_floor"]:
        assert rec.answer == 0.0
    else:
        assert rec.answer != 0.0


def test_salary_monotonicity_pairwise():
    answers = [
        _pipeline(dict(BASE, salary_min=100000, salary_max=s)).answer
        for s in (100000, 159999, 160000, 250000, 400000)
    ]
    assert answers == sorted(answers)
    assert answers[0] == 0.0 and answers[-1] > 0.0


@settings(max_examples=300, deadline=None)
@given(
    years_min=st.one_of(st.none(), st.integers(min_value=0, max_value=15)),
    family=st.sampled_from(["software engineer", "data engineer", "ai engineer", "data scientist"]),
    salary_max=st.one_of(st.none(), st.integers(min_value=50000, max_value=300000)),
)
def test_constraint_soundness(years_min, family, salary_max):
    posting = dict(BASE, family=family, title="Software Engineer")
    if years_min is not None:
        posting["years_min"] = years_min
    if salary_max is not None:
        posting["salary_max"] = salary_max
        posting["salary_min"] = 50000
    rec = _pipeline(posting)
    violated = (
        (salary_max is not None and salary_max < PROFILE["salary_floor"])
        or (years_min is not None and years_min > PROFILE["years_max"])
        or family in PROFILE["excluded_families"]
    )
    if violated:
        assert rec.answer == 0.0
        assert any(a.hard for a in rec.attempts)
