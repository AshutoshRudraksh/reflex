# Evals — Reflex v0.1

Built in the Pyx discipline: a frozen golden set, the protocol hashed
**before** the counted run, repeated runs over single reads, and the
benchmark checklist applied to every headline number.

## The frozen suite

- **Protocol hash:** `76faee69bda5f1013f26dcb0b7fa0ac5b3b56ecc68a7d5f00ba2f8b3bf47367d`
  (SHA-256 over scenarios.json + scripted.json + specs.json + accept.json;
  any change to those files is a new protocol version — `evals/PROTOCOL.md`).
- **Contents:** 44 scenarios across 3 specs — job.relevance (score, 18),
  access.review (choice, 14), spend.approval (boolean, 12) — in 4
  subgroups: clear-match, clear-mismatch, ambiguous, adversarial (8).
- **Counted run:** `python evals/run_evals.py`, 3 repetitions, all
  outcomes asserted identical. Raw result: `evals/results/latest.json`.

## Headline numbers

| Metric | Value | Baseline / comparator |
|--------|-------|-----------------------|
| Scenario agreement | **1.0000 (44/44)** | Hard-rule-decidable subset also 1.0; threshold for suite health was 0.95 |
| Per-spec agreement | 1.0 / 1.0 / 1.0 | — |
| Per-subgroup agreement | 1.0 on all four, incl. adversarial | — |
| job.relevance selective coverage | 0.2778 (5 allows / 18) | At accept threshold 0.6 |
| job.relevance selective risk | 0.0000 | Target: allows whose expected action was not allow |
| Determinism | 3/3 runs identical | Protocol requirement |

## Benchmark checklist (what limits these numbers)

- **What the number measures:** agreement between the reference runner
  (and, per PR8, the production cascade on 30/44 scenarios) and a
  *scripted oracle*. It measures contract and cascade correctness —
  routing, validation, hard-rule precedence, accept logic. It does
  **not** measure model quality; no real model is in this loop.
- **What it cannot show:** that a real System One or LLM backend would
  score these states the same way, or that the thresholds are right for
  production traffic. That requires the calibration path (PR5) on real
  labeled outcomes.
- **Why repeated runs beat the single read:** the harness is
  deterministic by construction, so the 3-run identity check is a
  regression tripwire for accidental nondeterminism (clocks, dict
  ordering, randomness), not a sampling exercise.
- **Support:** 44 scenarios is a contract suite, not a statistical
  sample; no confidence interval is claimed.

## Job-watcher outcome eval (PR6, separate from the frozen suite)

On the demo's own labeled outcomes (21 of 24 postings labeled), the
keyword local scorer at threshold 0.6 reaches coverage 0.5714 at
selective risk 0.1667 against the spec's 0.10 risk target — a miss,
reported as-is in PR-INDEX.md. This is the honest baseline the
calibration and compiler PRs are measured against: PR5's fitter would
refuse a guarantee at that threshold, and PR5b's compiled head
separates this labeled set perfectly in-sample (agreement 1.0 on its
training set — in-sample, so it evidences the compile path, not
generalization).
