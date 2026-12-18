# PR2 — Cascade execution path + fitted Policy

**Branch:** `pr2-cascade-policy` (based on `pr1-scaffold-core`)
**Design doc:** S3 (execution path), S4 (lifecycle / cold start), with the
S6 stronger-evidence rule for high-consequence specs

## What it does
- `reflex/core/policy.py` — `Policy` (frozen, content-hashed pydantic):
  `id`, `version`, `spec_id`, `accept_min_score`, `accept_answers`,
  `action_on_accept` (default ALLOW), `support`, `min_support_met`,
  `fit_set_hash`. `accepts(spec, answer, score)`:
  - score specs: accept when the score meets `accept_min_score` if set,
    otherwise accept any valid answer;
  - choice/boolean specs: accept when the answer is in `accept_answers`
    if set, otherwise accept any valid answer;
  - high-consequence specs: never accept unless `min_support_met` is True
    (S6 stronger-evidence rule).
- `reflex/core/cascade.py` — `Cascade(spec, policy, backends, deadline_ms=2000)`
  with `evaluate(state, tenant, decision_id, idempotency_key) -> DecisionRecord`:
  - tiers run in spec order against `spec.project_state(tier, state)`;
    a tier with no backend is skipped with no attempt recorded;
  - abstentions escalate; invalid outputs escalate and are recorded as
    `TierAttempt(invalid=True, invalid_reason=...)`;
  - the cascade stops at the first valid answer in all cases. A `hard`
    metadata result is a terminal denial: `accepted=True, action=BLOCK`,
    even with no policy. A policy acceptance yields
    `action=policy.action_on_accept`. No policy (S4 cold start) never
    accepts — the proposed answer is recorded and the action is ASK.
    A policy rejection likewise records the answer with `accepted=False`,
    action ASK;
  - no valid answer from any tier: fallback governs — defer → ASK,
    fail_closed → BLOCK, fail_open → ALLOW with `answer=None`
    (all with `accepted=False`; abstain reason from the last attempt, or
    `"all tiers abstained"` when there were no attempts);
  - shadow mode computes everything identically but writes `action=None`
    (FR-5); `accepted` still reflects the policy decision;
  - records carry a uuid decision id (unless supplied), ISO-8601 UTC
    timestamp, `state_hash`, the sorted `feature_manifest` (union of fields
    the attempted tiers were permitted to see), policy id/version/hash (or
    None), latency/cost totals summed from attempts, and
    `risk_estimate=None` (calibration supplies it in PR5);
  - a repeated `idempotency_key` returns the original record object
    without re-running any backend (in-memory store).

## Test evidence
`~/workspace/.venvs/reflex/bin/python -m pytest tests/ -q` from the worktree root:

**43 passed** (raw summary line: `43 passed in 0.83s`)

Breakdown: PR1's 11 tests unchanged and passing, plus 32 new —
`tests/test_policy.py` 11 passed, `tests/test_cascade.py` 20 passed,
`tests/test_cascade_properties.py` 1 passed. Coverage includes
cheapest-stop ordering, escalation on abstain, invalid escalation/marking,
hard-rule BLOCK with no policy (fake backend and the real RulesBackend),
score threshold accept/reject, choice `accept_answers`, no-policy cold
start, shadow `action=None`, all three fallbacks, record totals/feature
manifest/state projection, and idempotency.

## Formal properties (hypothesis, 200 examples)
Stated in plain words at the top of `tests/test_cascade_properties.py`:

1. **Terminal BLOCK** — if a record's action is BLOCK because a tier
   produced a hard valid answer, that answer is the record's answer and no
   later tier was ever invoked after the blocking tier. **Result: holds**
   (asserted via the scripted backends' call log: calls are always a prefix
   of the tier order, ending at the blocking tier).
2. **Sound ALLOW** — a record with action=ALLOW has `accepted=True` and an
   answer that passes `validate_answer`. **Result: holds**, scoped to
   non-fail-open specs (see simplifications).

## Simplifications / notes (recorded, not hidden)
- **Fail-open vs. the ALLOW property:** as literally stated ("any ALLOW
  record is accepted with a valid answer"), the brief's property
  contradicts its own fail-open fallback, which mandates
  `action=ALLOW, accepted=False, answer=None`. The property test is
  therefore scoped to defer-fallback specs and the fail-open exception is
  pinned by a unit test instead. This is a brief inconsistency, not an
  implementation deviation: both mandated behaviors are implemented.
- **Score threshold quantity:** `accepts` compares `accept_min_score`
  against the backend's `score` when one is supplied, and falls back to
  the numeric answer when `score` is None.
- **Feature manifest** counts only tiers that were actually attempted
  (a skipped, backend-less tier exposed no fields).
- **Valid-but-not-accepted** answers (policy rejection or no policy) get
  action ASK in active mode: the answer is recorded for audit/shadow use
  but the application is never authorized to act on it.
- Idempotency is an in-memory dict on the Cascade instance; durable
  idempotency belongs with record persistence in a later PR.
