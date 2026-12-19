"""Reference runner for the eval harness — now the production Cascade.

v0.1 carried a second, hand-written implementation of the cascade
semantics here (the core cascade did not exist when the harness was
built). Its action mapping for action-valued specs (``access.review``)
lived only in this file, so the PR8 integration comparison had to
exclude that spec: production Policy semantics and reference semantics
diverged.

v0.2 A2 removes the second implementation (PR11). This module is a
thin adapter: it builds a Policy from the suite's per-spec accept
config and runs the case through ``reflex.core.cascade.Cascade`` —
the same code path as the API, the CLI, and the demo. One semantics,
one implementation. The frozen suite's expectations were generated
under the old reference; they still hold because the unified semantics
agree with it on every frozen scenario (hard terminal -> block;
accepted -> the answer itself when a choice answer names an action,
else allow; no acceptance -> ask under the specs' defer fallback),
and the integration test now compares all 44 scenarios, access.review
included.

Deterministic by construction: no clocks feed any comparison;
latencies on attempts are recorded but excluded from outcome equality.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from reflex.core.backend import Backend
from reflex.core.cascade import Cascade
from reflex.core.policy import Policy
from reflex.core.records import TierAttempt
from reflex.core.spec import Action, DecisionSpec, DecisionType

DEADLINE_MS = 1000


class RunnerResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    answer: Any = None
    action: Action
    accepted: bool = False
    hard: bool = False
    attempts: list[TierAttempt] = []


def run_case(
    spec: DecisionSpec,
    state: dict[str, Any],
    backends: dict[str, Backend],
    accept_config: dict[str, Any],
) -> RunnerResult:
    """Run one state through the production cascade for ``spec``.

    The suite's accept config for the spec becomes the Policy:
    ``accept_min_score`` for score specs, ``accept_answers`` for
    choice/boolean specs; a spec with no accept entry accepts nothing.
    """
    cfg = accept_config.get(spec.id) or {}
    # The acceptance key must match the spec type: accept_min_score
    # for score specs, accept_answers for choice/boolean specs —
    # production Policy acceptance is type-branched, so a mismatched
    # key cannot be honored and must never silently degrade to
    # accept-all (Policy's None fields mean accept-all). When both
    # keys are present the type-matching key wins; the v0.1 reference
    # instead checked accept_min_score first on every spec type —
    # a divergence on a config shape the frozen suite never carries
    # (verified: evals/accept.json has exactly one key per spec).
    if spec.type == DecisionType.SCORE and "accept_min_score" in cfg:
        policy = Policy(
            id="eval-reference",
            version="1",
            spec_id=spec.id,
            accept_min_score=cfg["accept_min_score"],
            support=0,
            min_support_met=False,
            fit_set_hash="eval-reference",
        )
    elif spec.type != DecisionType.SCORE and "accept_answers" in cfg:
        policy = Policy(
            id="eval-reference",
            version="1",
            spec_id=spec.id,
            accept_answers=cfg["accept_answers"],
            support=0,
            min_support_met=False,
            fit_set_hash="eval-reference",
        )
    else:
        # No acceptance rule declared for this spec (missing entry,
        # empty config, or unrecognized keys): the reference accepts
        # NOTHING. Policy's None fields mean accept-all, so rejection
        # is encoded explicitly — the same encoding fit.py uses
        # (accept_answers=[] / accept_min_score=2.0). Building a
        # None/None policy here silently accepted everything (PR11
        # adversarial finding).
        policy = Policy(
            id="eval-reference",
            version="1",
            spec_id=spec.id,
            accept_answers=[],
            accept_min_score=2.0,
            support=0,
            min_support_met=False,
            fit_set_hash="eval-reference",
        )
    record = Cascade(spec, policy, backends, deadline_ms=DEADLINE_MS).evaluate(state)
    return RunnerResult(
        answer=record.answer,
        action=record.action if record.action is not None else Action.ASK,
        accepted=record.accepted,
        hard=any(a.hard for a in record.attempts),
        attempts=record.attempts,
    )
