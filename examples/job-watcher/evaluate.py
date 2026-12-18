"""Self-contained evaluation loop for the job-watcher example (S8).

NOTE: ``reflex.core.cascade`` / ``reflex.core.policy`` are being built in a
parallel PR and do not exist yet. This loop mirrors the design doc S3
execution path directly against the PR1 Backend contract: run tiers in
spec order, validate each proposed answer with ``validate_answer``, stop
at the first valid answer, and build one DecisionRecord per posting.
When the core cascade lands, this example adopts it and this loop goes away.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # repo root, for `reflex`

from reflex.adapters.rules import RulesBackend  # noqa: E402
from reflex.core.backend import Backend  # noqa: E402
from reflex.core.hashing import content_hash  # noqa: E402
from reflex.core.records import DecisionRecord, TierAttempt  # noqa: E402
from reflex.core.spec import Action, DecisionSpec, Mode  # noqa: E402
from reflex.core.validation import InvalidAnswer, validate_answer  # noqa: E402

from local_backend import LocalScorerBackend  # noqa: E402
from spec import build_rules, build_spec, load_profile  # noqa: E402

# Fixed timestamp keeps replay byte-stable for the demo's records.
FIXED_TIMESTAMP = "2026-01-01T00:00:00Z"
DEADLINE_MS = 1000


def default_backends(profile: dict[str, Any]) -> dict[str, Backend]:
    return {
        "rules": RulesBackend(build_rules(profile)),
        "local": LocalScorerBackend(profile),
    }


def local_only_backends(profile: dict[str, Any]) -> dict[str, Backend]:
    return {"local": LocalScorerBackend(profile)}


def evaluate_posting(
    spec: DecisionSpec,
    backends: dict[str, Backend],
    posting: dict[str, Any],
) -> DecisionRecord:
    """Run the tier loop for one posting and return its DecisionRecord."""
    state = dict(posting)
    attempts: list[TierAttempt] = []
    answer: Any = None
    accepted = False
    abstain_reason: str | None = None
    seen_fields: set[str] = set()

    for tier in spec.tiers:
        backend = backends.get(tier)
        if backend is None:
            continue  # tier not configured in this backend configuration
        projected = spec.project_state(tier, state)
        seen_fields.update(projected.keys())
        result = backend.decide(spec, projected, DEADLINE_MS)
        attempt = TierAttempt(
            attempt_id=f"{posting.get('id', 'unknown')}-{tier}",
            tier=tier,
            backend_name=result.backend_name,
            backend_version=result.backend_version,
            answer=result.answer,
            score=result.score,
            abstained=result.abstained,
            abstain_reason=result.abstain_reason,
            latency_ms=result.latency_ms,
            cost_estimate=result.cost_estimate,
        )
        if result.abstained:
            attempts.append(attempt)
            abstain_reason = result.abstain_reason
            continue
        try:
            validate_answer(spec, result.answer)
        except InvalidAnswer as exc:
            attempts.append(
                attempt.model_copy(
                    update={"invalid": True, "invalid_reason": str(exc)}
                )
            )
            abstain_reason = str(exc)
            continue
        attempts.append(attempt)
        answer = result.answer
        accepted = True
        abstain_reason = None
        break

    if not accepted:
        abstain_reason = abstain_reason or "no tier produced an answer"
    return DecisionRecord(
        decision_id=f"decision-{posting.get('id', 'unknown')}",
        timestamp=FIXED_TIMESTAMP,
        spec_id=spec.id,
        spec_version=spec.version,
        spec_hash=spec.content_hash(),
        state_hash=content_hash(state),
        feature_manifest=sorted(seen_fields),
        attempts=attempts,
        answer=answer,
        accepted=accepted,
        action=Action.ALLOW if accepted else Action.ASK,
        abstain_reason=None if accepted else abstain_reason,
        mode=spec.mode,
        total_latency_ms=sum(a.latency_ms for a in attempts),
        total_cost=sum(a.cost_estimate for a in attempts),
    )


def evaluate_all(
    postings: list[dict[str, Any]],
    backends: dict[str, Backend] | None = None,
    mode: Mode | str = Mode.SHADOW,
) -> tuple[DecisionSpec, list[DecisionRecord]]:
    """Evaluate every posting. In shadow mode nothing is suppressed:
    the returned list (the review list) contains one record per posting."""
    profile = load_profile()
    spec = build_spec(mode)
    chosen = backends if backends is not None else default_backends(profile)
    records = [evaluate_posting(spec, chosen, p) for p in postings]
    return spec, records
