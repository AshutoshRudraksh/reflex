"""Local keyword scorer backend for the job-watcher example (S8).

Deterministic, zero-cost, fully local. The answer IS the relevance score
(score-type spec), so ``BackendResult.score`` is set to the answer too.

Score = family match in title (0.35) + location allowed (0.20)
      + skill overlap (0.35 * fraction of profile skills found in
        title + description), then seniority adjustments:
        title contains "staff"/"principal" -> capped at 0.20;
        title contains "senior" -> -0.10, floored at 0.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

from reflex.core.backend import BackendResult
from reflex.core.spec import DecisionSpec

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spec import load_profile  # noqa: E402  (sibling module; hyphenated dir is not a package)


class LocalScorerBackend:
    name = "local-keyword"
    version = "1.0.0"
    tier = "local"

    def __init__(self, profile: dict[str, Any] | None = None):
        self._profile = profile or load_profile()

    def decide(
        self, spec: DecisionSpec, state: dict[str, Any], deadline_ms: int
    ) -> BackendResult:
        start = time.perf_counter()
        title = state.get("title")
        description = state.get("description")
        if not title or not description:
            return BackendResult(
                backend_name=self.name,
                backend_version=self.version,
                abstained=True,
                abstain_reason="title or description missing",
                latency_ms=(time.perf_counter() - start) * 1000.0,
                cost_estimate=0.0,
            )
        title_l = str(title).lower()
        text = f"{title} {description}".lower()
        profile = self._profile

        score = 0.0
        if any(family in title_l for family in profile["target_families"]):
            score += 0.35
        if state.get("location") in profile["locations"]:
            score += 0.20
        skills = profile["skills"]
        found = sum(1 for s in skills if s in text)
        if skills:
            score += 0.35 * (found / len(skills))

        if "staff" in title_l or "principal" in title_l:
            score = min(score, 0.20)
        elif "senior" in title_l:
            score = max(0.0, score - 0.10)

        answer = round(score, 6)
        return BackendResult(
            backend_name=self.name,
            backend_version=self.version,
            answer=answer,
            score=answer,
            latency_ms=(time.perf_counter() - start) * 1000.0,
            cost_estimate=0.0,
            metadata={"skills_matched": found, "skills_total": len(skills)},
        )
