"""Evaluation loop for the job-watcher example (S8), on the production cascade.

v0.1 carried a self-contained mirror of the design doc S3 execution
path here (its own NOTE said the loop would go away when the core
cascade landed). v0.2 A2 removes the mirror: every posting is decided
by ``reflex.core.cascade.Cascade`` — the same code path as the API,
the CLI, and the eval reference runner.

The demo policy is fitted from the example's own labeled outcomes
(``data/outcomes.json``) with ``reflex.calibration.fit_policy``: cold
proposals (a policy-less cascade) are joined to outcomes, and the
fitter certifies a threshold only under the bound-based rule (PR10).
With 21 labeled postings the spec's derived support floor for its
0.10 target at 95% confidence is 29 accepted, so the fitted policy
certifies nothing and accepts nothing — the honest result for this
much data, and the demo says so. Records still carry every proposal,
the policy's identity (policy_hash), and hard-rule terminal decisions;
run.py's review list and threshold report are computed from the
proposals exactly as before.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # repo root, for `reflex`

from reflex.adapters.rules import RulesBackend  # noqa: E402
from reflex.calibration.fit import LabeledExample, fit_policy  # noqa: E402
from reflex.core.backend import Backend  # noqa: E402
from reflex.core.cascade import Cascade  # noqa: E402
from reflex.core.policy import Policy  # noqa: E402
from reflex.core.records import DecisionRecord  # noqa: E402
from reflex.core.spec import DecisionSpec, Mode  # noqa: E402
from reflex.observability import AuditLog  # noqa: E402

from local_backend import LocalScorerBackend  # noqa: E402
from spec import build_rules, build_spec, load_profile  # noqa: E402

HERE = Path(__file__).resolve().parent
POSITIVE_OUTCOMES = {"saved", "applied", "interview"}
DEADLINE_MS = 1000


def default_backends(profile: dict[str, Any]) -> dict[str, Backend]:
    return {
        "rules": RulesBackend(build_rules(profile)),
        "local": LocalScorerBackend(profile),
    }


def local_only_backends(profile: dict[str, Any]) -> dict[str, Backend]:
    return {"local": LocalScorerBackend(profile)}


def _load_demo_data() -> tuple[list[dict[str, Any]], dict[str, str]]:
    postings = json.loads((HERE / "data" / "postings.json").read_text(encoding="utf-8"))
    outcomes = json.loads((HERE / "data" / "outcomes.json").read_text(encoding="utf-8"))
    return postings, {o["posting_id"]: o["outcome"] for o in outcomes}


def fit_demo_policy(
    spec: DecisionSpec, backends: dict[str, Backend]
) -> Policy:
    """Fit the demo policy from the example's labeled outcomes.

    Cold proposals come from a policy-less cascade over the demo
    postings; labels come from data/outcomes.json (positive = saved /
    applied / interview). Deterministic: same data, same policy.
    """
    postings, outcome_by_id = _load_demo_data()
    cold = Cascade(spec, None, backends, deadline_ms=DEADLINE_MS)
    examples: list[LabeledExample] = []
    for posting in postings:
        outcome = outcome_by_id.get(posting["id"])
        if outcome is None:
            continue
        record = cold.evaluate(dict(posting))
        if isinstance(record.answer, (int, float)):
            examples.append(
                LabeledExample(
                    score=float(record.answer),
                    correct=outcome in POSITIVE_OUTCOMES,
                )
            )
    fit = fit_policy(spec, examples, policy_id="job.relevance.demo", version="1.0.0")
    return Policy(**fit.policy)


def evaluate_posting(
    spec: DecisionSpec,
    backends: dict[str, Backend],
    posting: dict[str, Any],
    audit_log: AuditLog | None = None,
) -> DecisionRecord:
    """Decide one posting through the production cascade."""
    policy = fit_demo_policy(spec, backends)
    cascade = Cascade(spec, policy, backends, deadline_ms=DEADLINE_MS, audit_log=audit_log)
    return cascade.evaluate(
        dict(posting), decision_id=f"decision-{posting.get('id', 'unknown')}"
    )


def evaluate_all(
    postings: list[dict[str, Any]],
    backends: dict[str, Backend] | None = None,
    mode: Mode | str = Mode.SHADOW,
    audit_log: AuditLog | None = None,
) -> tuple[DecisionSpec, list[DecisionRecord]]:
    """Evaluate every posting. In shadow mode nothing is suppressed:
    the returned list (the review list) contains one record per posting."""
    profile = load_profile()
    spec = build_spec(mode)
    chosen = backends if backends is not None else default_backends(profile)
    policy = fit_demo_policy(spec, chosen)
    cascade = Cascade(spec, policy, chosen, deadline_ms=DEADLINE_MS, audit_log=audit_log)
    records = [
        cascade.evaluate(dict(p), decision_id=f"decision-{p.get('id', 'unknown')}")
        for p in postings
    ]
    return spec, records
