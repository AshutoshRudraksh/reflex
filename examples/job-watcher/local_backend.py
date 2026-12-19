"""Local keyword scorer backend for the job-watcher example (S8).

Deterministic, zero-cost, fully local. The answer IS the relevance score
(score-type spec), so ``BackendResult.score`` is set to the answer too.

Score = family match (0.35) + location allowed (0.20)
      + skill overlap (0.35 * fraction of profile skills found in
        title + description), then the level cap: a staff/principal
        title token caps the score at 0.20.

v0.2 A3 changes (research lane 11 traced the v0.1 misses to raw
substring matching):
- All matching runs on NORMALIZED text (lowercase; hyphens,
  underscores and punctuation collapse to spaces), on both sides —
  "Full-Stack" now matches the "full stack" family.
- Family credit comes from the title OR the posting's structured
  ``family`` field — Lyzr's "Core Engineer" title matched no family
  string, but its family field is "software engineer".
- Approved-family phrases are stripped from the title before the
  level cap, so "Member of Technical Staff" — an approved family —
  is not capped as a Staff-level role, while a genuine "Staff
  Software Engineer" still is.
- The blanket -0.10 "senior" title penalty is REMOVED. Seniority is
  handled by the typed years band in the rules tier when a posting
  states its years, and by nothing when it does not (Ashutosh's
  Dec 16, 2026 rule: the stated years and the skills are the gate,
  not title wording). Hard constraints (salary floor, years band,
  excluded families) live in spec.py's rules, not here.
"""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path
from typing import Any

from reflex.core.backend import BackendResult
from reflex.core.spec import DecisionSpec

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spec import load_profile  # noqa: E402  (sibling module; hyphenated dir is not a package)

_TOKEN_RUN = re.compile(r"[^\W_]+")


def normalize(text: Any) -> str:
    """Lowercase; tokens are runs of Unicode word characters
    (letters/digits in any script), joined by single spaces. The
    v0.2 first cut used an ASCII-only class, which split non-ASCII
    words into fragments ("café" -> "caf", and a homoglyph "Stаff"
    into "st ff") — the docstring said non-alphanumerics, and the
    regex did not do that (PR12 adversarial F5). Deliberate
    homoglyph substitution (a Cyrillic а inside "staff") still
    defeats token equality; that is a stated limit, not handled
    here."""
    return " ".join(_TOKEN_RUN.findall(str(text).lower()))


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
        profile = self._profile
        title_n = normalize(title)
        text_n = normalize(f"{title} {description}")
        families_n = [normalize(f) for f in profile["target_families"]]

        score = 0.0
        family_in_title = any(family in title_n for family in families_n)
        family_field = normalize(state.get("family", ""))
        if family_in_title or family_field in families_n:
            score += 0.35
        if state.get("location") in profile["locations"]:
            score += 0.20
        skills = profile["skills"]
        # Skill credit is token-contiguous, not substring: a profile
        # skill matches when its normalized token sequence appears as
        # a contiguous run in the posting's tokens. Substring matching
        # credited the single letter a skill like "C++" normalizes to
        # ("c") inside unrelated words ("services") (PR12 adversarial
        # F6).
        text_tokens = text_n.split()

        def _token_match(text_token: str, needle_token: str) -> bool:
            # Exact, or the text token is the needle's trailing-s
            # plural ("llms" evidences the skill "llm"; "services"
            # does not evidence "c").
            return text_token == needle_token or text_token == needle_token + "s"

        def _skill_found(skill: Any) -> bool:
            needle = normalize(skill).split()
            if not needle:
                return False
            n = len(needle)
            return any(
                all(
                    _token_match(text_tokens[i + j], needle[j]) for j in range(n)
                )
                for i in range(len(text_tokens) - n + 1)
            )

        found = sum(1 for s in skills if _skill_found(s))
        if skills:
            score += 0.35 * (found / len(skills))

        # Level cap, on title tokens AFTER approved-family phrases are
        # stripped: "member of technical staff" must not read as a
        # Staff-level title; "staff software engineer" must.
        # Exemption via the structured family field: when the posting
        # declares its family as an approved phrase that itself
        # carries the cap token ("member of technical staff"), the
        # title's wording — including rewordings like "Member of the
        # Technical Staff" that the verbatim strip cannot see — is
        # presentation, not a level signal (PR12 adversarial F7).
        cap_exempt = any(
            family_field == family
            and ("staff" in family.split() or "principal" in family.split())
            for family in families_n
        )
        if not cap_exempt:
            stripped = title_n
            for family in families_n:
                stripped = stripped.replace(family, " ")
            tokens = stripped.split()
            if "staff" in tokens or "principal" in tokens:
                score = min(score, 0.20)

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
