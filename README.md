# Reflex

A backend-agnostic decision runtime for AI agents. Reflex turns a repeated
question into a typed contract, routes it through rules today, with local
models, hosted System One backends, and frontier models behind the same
Backend contract as they land, learns from outcomes, and moves
trusted traffic to cheaper tiers as evidence accumulates. Agent decision
logic runs unchanged across model and tool backends: the interface is the
durable asset, and no hosted backend is required for correctness.

## What it does

- **Typed decisions.** Declare a Choice, Score, or Boolean question once,
  with a state schema, a risk target, and a fallback. Free-form prompting
  disappears from the decision boundary.
- **Tiered cascade.** Rules (`RulesBackend`) and local heads
  (`LocalHeadBackend`) are shipped today; hosted System One APIs, frontier
  LLMs, and human-escalation backends plug into the same `Backend` contract
  as they land (roadmap, not yet implemented in this repo).
- **Risk before confidence.** Calibration maps raw scores into an action
  policy fitted to a declared selective-error budget. New decisions start
  in shadow mode and earn automation only after minimum labeled support.
- **Auditable by construction.** Every decision records its spec hash,
  its policy hash when a policy was active (`null` when evaluated without a
  policy), tier attempts, timings, cost estimate, and eventual outcome.
- **Local is a destination.** Stable, high-volume decisions can be compiled
  into a local model and rolled back immutably if drift appears.

## Quickstart (local, free components only)

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev,api]"
.venv/bin/pytest
.venv/bin/reflex demo   # job-watcher MVP, end to end
```

## Layout

```
reflex/core/         specs, policy, cascade, records (imports no model SDK)
reflex/adapters/     rules adapter; local, System One, and LLM adapters land behind the same contract
reflex/calibration/  threshold fitting, risk-coverage curves, drift monitors
reflex/api/          FastAPI service
reflex/eval/         neutral replay and benchmark harness
reflex/compiler/     dataset export and local heads
examples/job-watcher/  the first vertical
schemas/             versioned JSON Schemas for the public contracts
ts/                  TypeScript mirrors of the contracts
tests/               unit, contract, property, replay, adversarial
docs/                PR write-ups (docs/prs/)
```

## Status

v0.2 (plus the PR #1 speed pass on `main`, which speeds up
`LocalHeadBackend.decide()` roughly 18x on a realistic head), built as a
series of small feature PRs; see `PR-INDEX.md`, `VERIFICATION.md`, and
`EVALS.md` at the repo root for what is proven and how. On a bare public
clone of `main`, `pytest` collects 204 tests (**198 passed, 6 skipped**
when off-repo real-world run artifacts are absent). License: Apache-2.0.

## References — and what is original here

Reflex invents none of the mathematics below. Each method is used as
published, and the source named is the source of truth for that method:

| Method | Where Reflex uses it | Source |
|---|---|---|
| Exact binomial confidence bounds | One-sided upper bound on certified risk (`fit_policy`, PR10) | Clopper, C. J. & Pearson, E. S. (1934). "The Use of Confidence or Fiducial Limits Illustrated in the Case of the Binomial." *Biometrika* 26(4), 404–413. https://doi.org/10.1093/biomet/26.4.404 |
| Risk-controlling prediction sets (RCPS) | The certification frame: a decision rule ships only when its risk is bounded at a stated confidence | Bates, S., Angelopoulos, A. N., Lei, L., Malik, J. & Jordan, M. I. (2024). "Distribution-Free, Risk-Controlling Prediction Sets." *Journal of the ACM* 71(2). https://arxiv.org/abs/2101.02703 |
| Learn then Test (LTT) | Fixed-sequence certification that stops at the first failure | Angelopoulos, A. N., Bates, S., Candès, E. J., Jordan, M. I. & Lei, L. (2024). "Learn then Test: Calibrating Predictive Algorithms to Achieve Risk Control." *Annals of Applied Statistics*. https://arxiv.org/abs/2110.01052 |
| Conformal prediction | Escalation thresholds in the cascade compiler | Angelopoulos, A. N. & Bates, S. (2023). "A Gentle Introduction to Conformal Prediction and Distribution-Free Uncertainty Quantification." *Foundations and Trends in Machine Learning* 16(4). https://arxiv.org/abs/2107.07511 — building on Vovk, V., Gammerman, A. & Shafer, G. (2005). *Algorithmic Learning in a Random World*. Springer. |
| Temperature scaling | LocalHead calibration (leave-one-out fit, T ≥ 1.0) | Guo, C., Pleiss, G., Sun, Y. & Weinberger, K. Q. (2017). "On Calibration of Modern Neural Networks." *ICML*. https://arxiv.org/abs/1706.04599 |
| Brier score | Calibration metrics (with ECE) reported beside every certified policy | Brier, G. W. (1950). "Verification of Forecasts Expressed in Terms of Probability." *Monthly Weather Review* 78(1), 1–3. |

What is Reflex's own contribution is the composition and the discipline,
all of it verifiable in `VERIFICATION.md` and `PR-INDEX.md`:

- **The cascade compiler itself** — repeated judgments compiled into a
  tiered cascade (rules → local head → LLM backends) whose escalation
  thresholds are set by the bounds above, not by intuition, with the
  policy carrying its `risk_bound` and `risk_confidence` as data.
- **Certification that can refuse** — support floors are derived from the
  bound (59 examples at 0.05/95%, 29 at 0.10/95%, 90 at 0.05/99%), and
  below the floor the system declines to certify rather than rounding
  down. A vacuous certification is reported as vacuous.
- **Leakage-proof promotion** — train/calibrate/certify splits are
  disjoint by construction, and the promotion gate fails on any
  train∩certify overlap or unverifiable head.
- **Proof over assertion** — frozen, hash-pinned evaluation suites,
  identical reruns (agreement 1.0000), and adversarial passes whose
  dropped findings are counted, not silently discarded.
