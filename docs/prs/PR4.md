# PR4 — Observability + audit

**Branch:** `pr4-observability-audit` (based on `pr1-scaffold-core`)
**Design doc:** S5 (storage/observability, telemetry boundary), S7
(evaluation metrics)

## What it does
- `reflex/observability.py`:
  - `MetricsReport` (frozen pydantic) + `compute_metrics(spec_id, records,
    outcomes)`: decisions, accepted, coverage, abstention rate, fallback
    rate, invalid-output rate, latency p50/p95 (nearest-rank on sorted
    `total_latency_ms`), total cost, cost per accepted (None when nothing
    was accepted), per-tier attempt and accept counts, selective risk over
    labeled accepted records (None when there are none), and
    labeled/unlabeled record counts.
  - `audit_records(records, specs) -> list[str]`: the formal audit
    invariants (below); an empty list means the record set is clean.
  - `AuditLog`: append-only JSON-lines writer emitting categorical metadata
    only — `{decision_id, spec_id, action, accepted, tier_of_answer,
    timestamp}` — plus an `AuditLog.read(path)` classmethod. Raw state and
    answers are never written (telemetry boundary, S5).
- `tests/test_observability.py`: synthetic `DecisionRecord` factory;
  hand-computed metrics fixture; one tamper test per audit invariant;
  metadata-only log test; a Hypothesis property test over randomly
  generated well-formed records.

## Audit invariants
- (a) every record's `spec_hash` equals its spec's `content_hash` (when the
  spec is known);
- (b) every accepted record has at least one non-abstained, non-invalid
  attempt whose answer equals the record answer;
- (c) every record with `action == "allow"` is accepted and its answer
  passes `validate_answer` against its spec;
- (d) record totals are complete: `total_latency_ms` >= max attempt latency
  and `total_cost` >= sum of attempt costs (within epsilon);
- (e) `decision_id`s are unique;
- (f) every record has at least one attempt OR an explicit `abstain_reason`
  (no empty traces).

Property-test statement: "every execution carries a complete audit record:
an accepted answer always traces to a valid attempt, and totals cover all
attempts."

## Test evidence
`pytest tests/ -q` → **22 passed in 1.35s** (11 pre-existing PR1 tests +
11 new observability tests, including the Hypothesis property test at 50
examples).

## Simplifications (recorded, not hidden)
- `fallback_rate` is an approximation: records carry no explicit
  "came from fallback" flag, so it counts records with `answer is None`
  and `accepted is False`, divided by decisions. The definition is
  documented on the field in code.
- `abstention_rate` counts records with no valid answer (no non-abstained,
  non-invalid attempt carrying an answer), which includes records whose
  only attempts were invalid.
- Selective risk uses the first outcome per decision when several exist.
- Invariant (c)'s validation step is skipped when the record's spec is not
  in the supplied `specs` dict (the acceptance half is still checked);
  invariant (a) likewise applies only to known specs.
