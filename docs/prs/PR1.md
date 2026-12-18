# PR1 — Scaffold + core types + decision model contracts

**Branch:** `pr1-scaffold-core`
**Design doc:** S1 (product definition), S3 (architecture), S5 (interfaces,
repository shape), S9 (Apache-2.0 licensing)

## What it does
- Repo scaffold per the design doc's repository shape: `reflex/core`,
  `reflex/adapters`, `reflex/calibration`, `reflex/api`, `reflex/eval`,
  `reflex/compiler` (populated by later PRs), `schemas/`, `ts/`, `tests/`,
  `examples/job-watcher/`.
- Core contracts (`reflex/core`): `DecisionSpec` (frozen, content-hashed;
  Choice/Score/Boolean; risk target; mode; fallback; consequence class;
  per-tier field permissions with `project_state` minimization),
  `Backend` protocol + `BackendResult` (backends propose, policy disposes),
  `DecisionRecord` / `TierAttempt` / `Outcome` (immutable audit entities),
  `validate_answer` (FR-2 boundary validation), canonical content hashing
  (FR-8).
- T0 rules adapter (`reflex/adapters/rules.py`): declarative hard
  constraints; match decides, no match abstains; hard denials flagged in
  result metadata for the cascade.
- Versioned JSON Schemas generated from the pydantic models
  (`schemas/decision-spec.schema.json`, `schemas/decision-record.schema.json`)
  and TypeScript mirrors of the contracts (`ts/reflex.ts`).
- README (description matches the public Reflex description) + Apache-2.0.

## Test evidence
`pytest tests/ -q` → **11 passed** (spec hashing/immutability/shape checks,
state minimization, choice/score/boolean validation, rules match/hard/abstain).
Raw output recorded at integration time in PR-INDEX.md.

## Simplifications (recorded, not hidden)
- The Backend protocol is synchronous in v0.1; the design doc shows the
  async shape. The seam is the durable asset; concurrency is a later PR.
