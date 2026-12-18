# PR5 — Calibration, drift, rollback

**Branch:** `pr5-calibration-drift` (from `pr1-scaffold-core`)
**Design doc:** S4 (calibrate / revert), S7 (evaluation), S3 (monitor)

## What it does

- `reflex/calibration/fit.py` (S4 calibrate, S7 evaluation)
  - `LabeledExample` / `CurvePoint` (pydantic, frozen).
  - `risk_coverage_curve(examples)`: candidate thresholds are the sorted
    unique scores descending plus `+inf` (accept none); per threshold,
    coverage = accepted/total and selective risk = incorrect/accepted
    (0.0 when none accepted).
  - `fit_policy(spec, examples, policy_id, version) -> FitResult`: picks
    the largest-coverage threshold with selective risk
    `<= spec.risk_target` and support `>= spec.min_support`. Emits a
    self-contained plain dict shaped exactly like the Policy contract —
    `{id, version, spec_id, accept_min_score, accept_answers,
    action_on_accept: "allow", support, min_support_met, fit_set_hash}` —
    so integration with `reflex.core.policy.Policy` (parallel PR, not in
    this worktree) is a trivial construction from the dict.
    `fit_set_hash` is `content_hash` of the sorted example tuples, so the
    fit is deterministic and order-independent: same multiset of examples
    → identical `FitResult`.
  - "Accepts nothing" encoding: when no threshold qualifies,
    `chosen_threshold=None`, `guarantee_established=False`, and the policy
    sets `accept_min_score=2.0` (above any legal score) with
    `accept_answers=[]`. `accept_min_score=None` is deliberately not used.
  - `calibration_metrics(examples)`: Brier score and ECE (10 equal-width
    bins) for score-type decisions, pure Python. Returns both short and
    long key names (`brier`/`brier_score`, `ece`/`expected_calibration_error`, `n`).
- `reflex/calibration/drift.py` (S3 monitor)
  - `population_stability_index(reference, current, bins=10)`: equal-width
    bins over [0, 1], epsilon-smoothed (1e-4) proportions.
  - `detect_drift(...) -> DriftReport{psi, coverage_delta, drifted,
    reference_n, current_n}`; drifted iff `psi > 0.2` or
    `|coverage_delta| > 0.1` (thresholds parameterisable).
- `reflex/calibration/registry.py` (S4 revert)
  - `PolicyRegistry`: per-`spec_id` activation stack. `activate` validates
    `spec_id` and pushes a deep copy; `active` / `history` (oldest-first);
    `rollback` pops the active policy and restores/returns the previous
    one, raising `LookupError` when no previous version exists. Deep copies
    on store and return mean caller mutation cannot corrupt the stack.

## Test evidence

Raw pytest summary line (from worktree root,
`~/workspace/.venvs/reflex/bin/python -m pytest tests/ -q`):

```
22 passed in 0.52s
```

That is the 11 pre-existing PR1 tests plus 11 new tests in
`tests/test_calibration.py`. No PR1 files or tests were edited.

### Simulation numbers (test a, seeded)

Generator: `rng = random.Random(7)`, n=600, `score = rng.random()`,
`correct = rng.random() < score`; fit on first 300, evaluate on held-out 300.
Spec: score type, `risk_target=0.05`, `min_support=30`.

- Fitted threshold: **0.8842665555254468**
- Fit-set support / coverage / selective risk: **31 / 0.1033 / 0.0323**
- Held-out accepted / coverage / selective risk: **34 / 0.1133 / 0.0588**
- Held-out selective risk 0.0588 ≤ target + 0.03 (0.08) — passes, with
  `guarantee_established=True`.
- Whole-set calibration metrics: Brier 0.1729, ECE 0.0328 (n=600).

### Rollback property result (test f)

Property, in plain words (also at the top of the test file):
"rollback restores the exact prior policy state."

Hypothesis test (60 examples, sequences of 2–12 unique-version policy
activations): after rollback, the restored policy's `content_hash` equals
the hash of the policy active immediately before the last activation, and
the restored policy equals that prior policy dict exactly. **Passed.**

Other tests: hand-checked curve fixture (exact coverage/risk/support at
every threshold, coverage non-increasing as threshold rises), determinism
(including reversed input order and identical `fit_set_hash`), drift
(identical distributions → small PSI, not drifted; +0.3-shifted → drifted;
coverage-delta alone triggers), Brier/ECE on perfect (0.0) and worst (1.0)
predictors, accepts-nothing encoding, registry stack semantics.

## Simplifications (recorded, not hidden)

- Statistics are pure Python (stdlib + pydantic only); no numpy/sklearn,
  per the PR constraint. PSI binning is equal-width on [0, 1] only, which
  matches score-type decisions; non-[0,1] scores are clamped into the
  edge bins.
- `accept_answers` is `None` for a threshold-fitted (score) policy — the
  threshold is the acceptance rule — and `[]` only in the
  accepts-nothing encoding.
- Registry is in-memory only; persistence/replay is left to integration
  with the records layer.
- No dependency on `reflex.core.policy.Policy` (parallel PR): calibration
  outputs are self-contained in `reflex/calibration/` plus the
  Policy-shaped dict described above.
