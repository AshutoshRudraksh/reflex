# Evals — Reflex v0.2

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
current `main` (post-A3) local scorer at threshold 0.6 accepts 13 of 21
labeled postings (**coverage 0.6190, selective risk 0.1538**; historical
v0.1 pre-A3 baseline was 12 of 21, coverage 0.5714, selective risk
0.1667) against the spec's 0.10 risk target — a miss, reported as-is in
PR-INDEX.md. This is the honest baseline the
calibration and compiler PRs are measured against: PR5's fitter would
refuse a guarantee at that threshold, and PR5b's compiled head
separates this labeled set perfectly in-sample (agreement 1.0 on its
training set — in-sample, so it evidences the compile path, not
generalization).

## v0.2 suites

v0.2 adds one suite per root-cause fix (A1 calibration, A2 cascade,
A3 job-vertical constraints). The v0.1 44-scenario frozen suite is
unchanged in contents and in protocol hash; PR11 changed its
runner, not the suite.

### PR10 calibration suite (A1 — bound-based certification)

- **Protocol hash:** `404e288068a7b012a69b858519817318da00239f0d4a76c4d5ba69a8a86dc3b8`
  (recorded BEFORE the counted runs; protocol
  `reflex-calibration-suite-v1`, SHA-256 over `suite.json`).
- **Contents:** 8 scenarios — PR5 replays (seed-7 fit-300 and
  full-600, both expected to certify **nothing** at 0.05/95%),
  attainable fits (strong scorer, n=1500, seeds 0 and 3, certifying
  with bounds 0.0488 / 0.0494), fixed-sequence fixtures (grid
  certifies at 0.3 with bound 0.0311; stop-at-first-failure
  certifies nothing), the PR5-shape fixture (31 accepted / 1 error —
  rejected), and a perfect-200 fixture (certifies at 0.99, bound
  0.0149).
- **Counted run:** 3 repetitions, all outcomes identical.

| Metric | Value | Baseline / comparator |
|--------|-------|-----------------------|
| Scenario agreement | **1.0000 (8/8)** | Suite-health threshold per v0.1 practice: 0.95 |
| Determinism | 3/3 runs identical | Protocol requirement |
| PR5 replays certifying | 0/2 (as expected) | v0.1 fitter certified the fit-300 case |
| Attainable fits certifying | 2/2 (as expected) | Bounds 0.0488 and 0.0494, both ≤ 0.05 |

**Benchmark checklist.** What the number measures: agreement
between the PR10 fitter and the frozen expected outcomes — that
certification is issued exactly when the fixed-sequence
Clopper–Pearson bound clears the target at derived support. What it
cannot show: that any real labeled dataset certifies (at PR5
settings the honest result is refusal; certification on real
traffic waits on the v0.3 outcomes dataset). Support: 8 scenarios
is a contract suite, not a statistical sample; the statistical
evidence for the rule itself is the 200-seed breach simulation in
VERIFICATION.md §5, not this suite.

### PR11 frozen suite (A2 — one cascade semantics)

- **Protocol hash:** `76faee69bda5f1013f26dcb0b7fa0ac5b3b56ecc68a7d5f00ba2f8b3bf47367d`
  — **identical to v0.1's**. The suite was never modified; PR11
  unified the runner under it (the eval reference runner is now a
  thin adapter over the production Cascade).
- **Contents:** the v0.1 suite unchanged — 44 scenarios across 3
  specs: job.relevance (score, 18), access.review (choice, 14),
  spend.approval (boolean, 12); subgroups clear-match,
  clear-mismatch, ambiguous, adversarial (8).
- **Counted run:** `python evals/run_evals.py`, 3 repetitions, all
  outcomes identical.

| Metric | Value | Baseline / comparator |
|--------|-------|-----------------------|
| Scenario agreement | **1.0000 (44/44)** | v0.1: 1.0000 (44/44) via the separate reference runner |
| Cascade/reference agreement | **44/44 by construction** (one runner) | v0.1 (PR8): 30/44, access.review excluded by a documented semantic difference |
| Per-spec agreement | job.relevance 1.0, access.review 1.0, spend.approval 1.0 | access.review previously excluded |
| Determinism | 3/3 runs identical | Protocol requirement |

**Benchmark checklist.** What the number measures: that the single
production cascade reproduces the expected action on every
scenario, with no second semantics anywhere in the repo — for the 6
historically divergent access.review cases, the reference runner's
action mapping was adopted into the cascade (an accepted answer
naming an action maps to itself for CHOICE specs). What it cannot
show: unchanged from v0.1 — no real model is in this loop.
Support: 44 scenarios is a contract suite, not a statistical
sample; no confidence interval is claimed.

### PR12 18-posting regression suite (A3 — structured constraints)

> **Hard rule: this suite is a regression/acceptance gate for the
> 6 known misses only — never a selective-risk certification.**
> 18 postings cannot bound selective risk; certification waits for
> the v0.3 outcomes dataset. This suite must never be cited as a
> risk guarantee, in this file or anywhere else.

- **Protocol hash:** `a6dec9496e5a8248799410da334099421b651571b2a3c9d2ea76b77f8fa56e31`
  (suite + labels hashed BEFORE any counted run; labels grounded
  one-by-one in `ranked-review.md`, `real_profile.json`, the
  postings' own text, and named standing rules).
- **Contents:** the 18 real postings from the Dec 18, 2026 live
  run, frozen as a labeled suite: **15 LABELED** (12 ACCEPT,
  3 REJECT), **3 AMBIGUOUS excluded from counting** (Coral AI and
  Stability AI — salary bands straddle the $160K floor and neither
  source states whether the floor binds band min or max; Norm —
  exactly 5+ years against an approximate ~5-year cap). The 6 known
  misses it gates on: Simile MTS title capped by "staff" · Lyzr
  family signal in the structured field, not the title · Thumbtack
  hyphenated "Full-Stack" missed · Rillet skill fit under-measured
  by substring matching · Evolent $132–142K below the $160K floor
  (the scorer had no salary constraint) · Factory data-engineering
  role passing at 0.60.
- **Counted run:** 3 repetitions over the 15 labeled postings, all
  outcomes identical. (A first attempt under an earlier exclusion
  mechanism scored 14/15 — Rillet false-fired; the mechanism was
  replaced and the machinery deleted before the counted runs of
  record. See PR12.md.)

| Metric | Value | Baseline / comparator |
|--------|-------|-----------------------|
| Scenario agreement | **1.0000 (15/15)** | Old (substring) scorer reproduced all 6 misses |
| Known misses flipped | **6 / 6** | Simile 0.20→0.70, Lyzr 0.25→0.70, Thumbtack 0.25→0.60, Rillet 0.55→0.65, Evolent 0.65→0.0 (hard), Factory 0.60→0.0 (hard) |
| Determinism | 3/3 runs identical | Protocol requirement |

**Benchmark checklist.** What the number measures: that the
structured-constraint pipeline (typed salary floor, years band,
excluded/approved families, normalized matching) decides these
real postings as labeled — the 6 misses fixed at the
type/constraint layer, not patched per posting. What it cannot
show: anything statistical (see the hard rule above); agreement on
the postings the misses were drawn from is a regression gate, not
generalization evidence. Support: 15 labeled postings after
AMBIGUOUS exclusions — a labeled regression set, not a sample.
