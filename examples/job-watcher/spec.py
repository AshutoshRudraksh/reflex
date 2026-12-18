"""DecisionSpec and hard rules for the job-watcher example (design doc S8).

The profile is a generic software-engineering / applied-AI profile; it
contains no real person's data.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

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
    families is decided 0.0 immediately and terminally."""
    return [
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
