# Reflex v0.1 — PR Index

Built as a swarm of small feature PRs against the design document
(`../reflex-design-doc/reflex-design-doc.pdf`). Every PR was built on its
own branch, in parallel where the contracts allowed, and merged into
`main` only after its tests ran green. **This repository is public at
github.com/AshutoshRudraksh/reflex (v0.1, main @ d9e6385). v0.2 work
merges to a local integration branch only after its gates pass;
any push is the owner's separate ship review.**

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
| PR10 | `pr10-a1-certification` | S4, S6 | Bound-based risk certification (A1): one-sided Clopper–Pearson upper bound, fixed-sequence (LTT/RCPS) certification stopping at first failure, derived `min_support` floor (59 @ 0.05/95%, 29 @ 0.10/95%, 90 @ 0.05/99%); policy carries `risk_bound`/`risk_confidence`; compiler hygiene — disjoint train/calibrate/certify splits, promotion gate fails on train∩certify and on unverifiable heads | 123 tests passed (102 + 21 new); pinned PR5 regression rejects threshold 0.8842665555254468 (CP bound 0.1441 @ 95%); breach sims (200 seeds): PR5 protocol new rule 0/200 certified (vacuous, reported as such), old rule breached 90.0%; attainable protocol new rule 3.0% breach vs old 46.5%; frozen calibration suite (8 scenarios) hash `404e2880…`, 3 identical runs, agreement 1.0000; adversarial: 5 survived, all fixed + regression tests, 6 dropped |
| PR11 | `pr11-a2-one-cascade` (+ `pr11b-a2-adversarial-fixes`) | S3, S5, S7 | One cascade semantics (A2): every entry point (API, CLI, demo, eval reference) routed through `reflex.core.cascade`; `api/runner.py` and the demo mirror loop deleted; escalation on valid-but-rejected as well as abstain/invalid; audit invariants that bite — shadow-with-action, accepted/active-action without `policy_hash` are violations, P2 fail-open ALLOW a named exception inside the logic; `AuditLog` wired into the cascade path and surfaced by `/v1/metrics`; `access.review` unified (for the 6 divergent cases the eval reference's action mapping won; production's acceptance modeling won for acceptance) | 149 tests passed on the branch; Hypothesis reference-semantics property, 500 examples; frozen 44-scenario suite — protocol hash UNCHANGED from v0.1 (`76faee69…`), 3 identical runs, agreement 1.0000 (44/44); demo headline numbers identical before/after with record shapes fixed, audit violations 0; 18 real postings re-run through the production cascade only — all records non-null `policy_hash`/`spec_hash`, 0 violations; adversarial: 7 survived, all fixed on `pr11b` + 13 regression tests, 8 dropped |
| PR12 | `pr12-a3-constraints` | S3, S4, S8 | Structured constraints for the job vertical (A3): typed fields (salary floor, years band, excluded families/categories) evaluated as hard rules in the rules tier; normalized (case/hyphen/whitespace) title/skill/family matching; senior title penalty deleted — seniority is the years band's job | 177 tests passed on the branch (incl. PR11b regressions); Hypothesis @300 ×3 (normalization invariance, salary monotonicity, constraint soundness); frozen 18-posting regression suite — 15 labeled counted, 3 AMBIGUOUS excluded, hash `a6dec949…` frozen before counted runs, 3 identical runs, agreement 1.0000 (15/15); all 6 known misses flip (score diff in the proof folder); adversarial: 7 survived, all fixed on `pr12b-a3-adversarial-fixes` + 9 regression tests, ~50 dropped. **Regression/acceptance gate only — never a selective-risk certification** |
| PR13 | `pr13-integration-records` | S3–S8 (records) | Integration + records, no new behavior: PR10–PR12 merged in order (A1 → A2 → A3) onto `v0.2-integration`; full gate re-run on the integrated tree; PR-INDEX / VERIFICATION / EVALS updated with v0.2 results incl. the corrected bound-based calibration claim (§3) | See the v0.2 full-suite note below |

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

## Full-suite result on `v0.2-integration` (v0.2 head)

```
186 passed, 2 warnings — two independent runs of the final
integration head (incl. both adversarial-fix follow-ups, pr11b and
pr12b). The 6 real-artifact-gated miss-case tests skip in a bare
checkout without the real-world-run artifacts and pass when they
are present; either way 0 regressions vs the 102 v0.1 baseline.
```
