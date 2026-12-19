"""DecisionSpec and hard rules for the job-watcher example (design doc S8).

The profile is a generic software-engineering / applied-AI profile; it
contains no real person's data.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

_TOKEN_RUN = re.compile(r"[^\W_]+")


def _lead_token(phrase: Any) -> str:
    """First normalized word token of a phrase ("Data-Engineer" ->
    "data"). Tokenized with the same rule the scorer's normalize()
    uses — a whitespace split left hyphenated phrases as one
    unmatchable token (PR12 adversarial F4)."""
    tokens = _TOKEN_RUN.findall(str(phrase).lower())
    return tokens[0] if tokens else ""

from reflex.core.spec import (
    ConsequenceClass,
    DecisionSpec,
    DecisionType,
    Fallback,
    Mode,
)

HERE = Path(__file__).resolve().parent


def load_profile(path: Path | None = None) -> dict[str, Any]:
    return json.loads((path or HERE / "profile.json").read_text(encoding="utf-8"))


def build_rules(profile: dict[str, Any]) -> list[dict[str, Any]]:
    """Hard rules: a posting outside the allowed locations or target
    families is decided 0.0 immediately and terminally.

    v0.2 A3 adds the typed constraint rules, emitted only when the
    profile carries the constraint: ``salary_floor`` (a posting whose
    typed ``salary_max`` tops out below the floor is out),
    ``years_max`` (a posting whose typed ``years_min`` exceeds the
    band is out), and ``excluded_families``. Constraints live here, in
    the rules tier, as hard rules — not as score penalties (research
    lane 11: soft penalties leak violations). A posting without the
    typed field is unconstrained on that axis: the comparison ops do
    not fire on a missing value, so an unknown salary is never treated
    as a below-floor salary.
    """
    rules = [
        {
            "name": "location-not-allowed",
            "field": "location",
            "op": "not_in",
            "value": list(profile["locations"]),
            "answer": 0.0,
            "hard": True,
            "reason": "location outside the profile's allowed locations",
        },
        {
            "name": "family-not-targeted",
            "field": "family",
            "op": "not_in",
            "value": list(profile["target_families"]),
            "answer": 0.0,
            "hard": True,
            "reason": "job family outside the profile's target families",
        },
    ]
    if profile.get("excluded_families"):
        rules.append(
            {
                "name": "family-excluded",
                "field": "family",
                "op": "in",
                "value": list(profile["excluded_families"]),
                "answer": 0.0,
                "hard": True,
                "reason": "job family is on the profile's excluded list",
            }
        )
        # The category also fires from the posting's own skills
        # list: Factory's "Software Engineer, Data and AI" carries
        # family "software engineer", so the field rule alone can
        # never see its data category — but its skills list declares
        # "data" as a core skill, and its stated requirement is data
        # engineering. A posting that lists an excluded category as
        # a core skill is self-identifying as that category. (First
        # mechanism tried — title segment lead tokens — false-fired
        # on Rillet, a software role at a data-product company; the
        # skills signal separates the two grounded cases. See
        # PR12.md.)
        lead_tokens = sorted(
            {t for t in (_lead_token(p) for p in profile["excluded_families"]) if t}
        )
        for token in lead_tokens:
            rules.append(
                {
                    "name": f"excluded-skill-{token}",
                    "field": "skills",
                    "op": "contains_token",
                    "value": token,
                    "answer": 0.0,
                    "hard": True,
                    "reason": "posting lists an excluded category as a core skill",
                }
            )
    if profile.get("salary_floor") is not None:
        rules.append(
            {
                "name": "salary-below-floor",
                "field": "salary_max",
                "op": "lt",
                "value": profile["salary_floor"],
                "answer": 0.0,
                "hard": True,
                "reason": "salary band tops out below the profile's floor",
            }
        )
    if profile.get("years_max") is not None:
        rules.append(
            {
                "name": "years-above-band",
                "field": "years_min",
                "op": "gt",
                "value": profile["years_max"],
                "answer": 0.0,
                "hard": True,
                "reason": "posting requires more years than the profile's band",
            }
        )
    return rules


def build_spec(mode: Mode | str = Mode.SHADOW) -> DecisionSpec:
    return DecisionSpec(
        id="job.relevance",
        version="1.0.0",
        type=DecisionType.SCORE,
        range=(0.0, 1.0),
        risk_target=0.10,
        mode=Mode(mode),
        tiers=["rules", "local"],
        fallback=Fallback.DEFER,
        consequence_class=ConsequenceClass.LOW,
        min_support=10,
    )
