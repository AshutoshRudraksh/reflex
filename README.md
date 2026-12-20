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
