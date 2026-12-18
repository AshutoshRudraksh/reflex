# Reflex v0.1 — PR Index

Built as a swarm of small feature PRs against the design document
(`../reflex-design-doc/reflex-design-doc.pdf`). Every PR was built on its
own branch, in parallel where the contracts allowed, and merged into
`main` only after its tests ran green. **Nothing in this repository has
been published or pushed anywhere; go-live is the owner's review.**

| PR | Branch | Design doc | What it delivers | Evidence |
|----|--------|-----------|------------------|----------|
| PR1 | `pr1-scaffold-core` | S1, S3, S5, S9 | Scaffold, core contracts (DecisionSpec, Backend, DecisionRecord, Outcome), boundary validation, content hashing, T0 rules adapter, JSON Schemas, TS type mirrors, README, Apache-2.0 | 11 tests passed |
| PR2 | `pr2-cascade-policy` | S3, S4, S6 | Policy engine + execution cascade: tier order, escalation, hard-rule BLOCK, accept regions, fallbacks, shadow mode, idempotency | 32 tests passed (incl. Hypothesis properties, 200 examples) |
| PR3 | `pr3-storage-api` | S5 | SQLite append-only store, FastAPI surface (evaluate / outcomes / policies:fit / metrics / replays), CLI, TypeScript client | 20 tests passed; `tsc --noEmit` clean |
| PR4 | `pr4-observability-audit` | S5, S7 | Metrics (coverage, selective risk, calibration joins, latency/cost) + the audit-invariant checker + metadata-only audit log | 11 tests passed (incl. Hypothesis, 50 examples) |
| PR5 | `pr5-calibration-drift` | S3, S4, S7 | Threshold fitting on the risk-coverage curve, Brier/ECE, PSI drift detection, versioned policy registry with exact rollback | 11 tests passed (incl. Hypothesis rollback property, 60 examples) |
| PR5b | `pr5b-compiler` | S3, S4 | Local-head compiler (deterministic token log-odds) + promotion gate; head serves through the standard Backend contract | 4 tests passed |
| PR6 | `pr6-job-watcher` | S8 | Job-watcher MVP: spec, rules, local scorer, 24 synthetic postings, 21 outcomes, ranked shadow review + report | 5 acceptance tests passed; end-to-end run recorded below |
| PR7 | `pr7-eval-harness` | S7 | Frozen golden suite (44 scenarios, 3 specs, 8 adversarial), hashed protocol, reference runner, 3× repeated runs | 5 tests passed; agreement 1.0000 over 3 identical runs |
| PR8 | `pr8-integration` | S3, S8 | Core exports, cross-PR composition proofs, `reflex demo` | 3 tests passed |

## Full-suite result on `main` (integration head)

```
102 passed, 1 warning in 2.09s
```
(1 warning: Starlette TestClient deprecation notice, cosmetic.)

## End-to-end run record (job-watcher MVP path, `reflex demo`)

- 24 postings evaluated in shadow mode; ranked review lists all 24
  (shadow suppresses none).
- Labeled 21, unlabeled 3; at threshold 0.6: accepted 12,
  **coverage 0.5714, selective risk 0.1667** against a 0.10 target —
  the demo's keyword scorer honestly misses its risk target on this
  small set (2 accepted-but-dismissed postings); the calibration path
  (PR5) exists precisely to fit a threshold that respects the target.
  Reported, not tuned away.
- Total cost 0.00 (local tiers only), mean latency 0.008 ms.

## Live-server smoke (real uvicorn, not TestClient)

`POST /v1/decisions/job.relevance:evaluate` with a hard-rule state
returned a persisted DecisionRecord; `GET /v1/metrics/job.relevance`
reported `decisions=1, accepted=1, coverage=1.0` from the SQLite store.

## Verification and evals

See `VERIFICATION.md` (formal properties + audit invariants, with
results) and `EVALS.md` (frozen protocol, headline numbers, baselines,
and what limits them).
