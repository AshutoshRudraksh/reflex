# Verification — Reflex v0.2

Verification spend order (PStack): empirical runs against the real
artifact first, formal verification where a property can be stated,
review last. Every claim below names its run.

## 1. Empirical runs

| Run | Command | Result |
|-----|---------|--------|
| Full test suite on `main` (`ad8360e`) | `pytest tests/ -q` | **188 passed, 6 skipped** (194 collected; 6 require off-repo real-world run artifacts), 2 warnings |
| Eval suite (counted run) | `python evals/run_evals.py` | 44/44 scenarios, 3 runs identical |
| Job-watcher end to end | `reflex demo` | 24 decisions, 21 labeled, 13 accepted @0.6, **coverage 0.6190, selective risk 0.1538**, 0 audit violations (target 0.10 — missed, reported) |
| Live API smoke | uvicorn + curl evaluate/metrics | Record persisted; metrics read back from SQLite |
| TypeScript contracts | `tsc --noEmit -p ts/tsconfig.json` | Clean, exit 0 |

## 2. Formal properties stated and checked

**P1 — A blocked decision is terminal (PR2, Hypothesis, 200 examples).**
For randomly generated backend behaviors, once a tier produces a hard
BLOCK, no later tier is invoked (the backend call log is a prefix of the
tier order ending at the blocking tier) and the record's answer is the
blocking answer. **Result: holds.**

**P2 — ALLOW is sound (PR2, Hypothesis, 200 examples).**
Any record with action ALLOW (outside the fail-open fallback, which by
design returns ALLOW with no answer — the exception is pinned by a unit
test) has accepted=True and an answer that passes `validate_answer`
against its spec. **Result: holds on the stated scope.**

**P3 — Every execution carries a complete audit record (PR4,
Hypothesis, 50 examples + tamper tests).**
The audit invariants: spec hash matches the spec; every accepted answer
traces to a non-abstained, non-invalid attempt with the same answer;
ALLOW implies accepted + valid; record totals cover all attempt
latencies and costs; decision IDs are unique; no empty traces. Each
invariant also has a dedicated tamper test proving the checker catches
its violation class. **Result: holds; all 6 tamper classes caught.**
Cross-checked in integration: production Cascade records over the
frozen suite pass `audit_records` with zero violations (PR8).

**P4 — Rollback restores the exact prior policy state (PR5,
Hypothesis, 60 examples).**
For random sequences of 2–12 policy activations, `rollback()` returns a
policy whose content hash equals the hash of the policy active before
the last activation. **Result: holds.**

**P5 — Compilation is gated (PR5b, unit).**
A head trained on the job-watcher labeled set passes the promotion
gate; a head trained on two examples does not. Training is
deterministic (identical content hash across runs). **Result: holds.**

**P6 — Cascade/reference agreement (PR8; superseded by P13 in v0.2 PR11).**
In v0.1 (PR8), the production cascade reproduced the expected action on
30/44 scenarios (`access.review` was excluded by a documented semantic
difference). In v0.2 (PR11, see **P13** below), the eval runner was
unified onto the production `Cascade`, giving **44/44 agreement** across
all three specs including `access.review`.

## 3. Calibration evidence — CORRECTED in v0.2 (PR10)

> **This section replaces the v0.1 wording in full. The v0.1 claim
> does not survive bound-based checking and must not be quoted.**

v0.1 reported, for the PR5 seeded simulation (random.Random(7),
n=600, fit 300 / held-out 300, risk target 0.05, min support 30):
fitted threshold 0.8843, held-out empirical selective risk **0.0588**
at coverage 0.1133, described as within a pre-registered tolerance
(target + 0.03), with Brier 0.1729 / ECE 0.0328. No confidence bound
was computed anywhere in v0.1.

**Corrected, bound-based statement (PR10):** on PR5's own fit set
(1 error / 31 accepted vs the 0.05 target), the exact one-sided 95%
Clopper–Pearson upper bound is **0.1441** — roughly 3× the target.
**No guarantee was established on that data, and none is claimed.**
Under PR10 the threshold 0.8842665555254468 is rejected (pinned
regression). Certification now requires, all three: (a) the
fixed-sequence Clopper–Pearson upper bound at the spec's
`risk_confidence` ≤ `risk_target`; (b) accepted support meets the
derived floor `min_support_for(target, confidence)` (59 @ 0.05/95%,
29 @ 0.10/95%); (c) the claim a certified policy carries is the
bound itself (`risk_bound` at `risk_confidence`), not the empirical
risk. Where certification is attainable (n=1500 protocol, §5), the
new rule certifies routinely and breaches at 3.0%, inside δ. The
v0.1 Brier/ECE figures are descriptive statistics of that
simulation only; they were never a risk guarantee and are not
re-stated as one. Drift evidence is unchanged (PSI flags a
+0.3-shifted distribution, quiet on an identical one).

## 4. What is NOT verified

- No hosted backend (System One API, frontier LLM) is implemented;
  T2/T3 exist as contract + scripted stand-ins. Backend-semantics
  equivalence across real providers is unproven (design doc risk).
- The Backend protocol is synchronous in v0.1 (design doc shows async).
- access.review action semantics differed between Policy and the
  eval reference runner in v0.1 (PR8 write-up); **resolved in v0.2
  PR11** — one cascade semantics, the reference runner is an adapter
  over it (§5, P14).
- The API's `policies:fit` endpoint registers caller-fitted policies;
  fitting itself lives in `reflex/calibration` and is not yet wired
  into the HTTP surface.

## 5. v0.2 additions (PR10–PR12)

### Empirical runs

| Run | Result |
|-----|--------|
| Full suite after PR10 | **123 passed** (102 baseline + 21 new), 0 regressions |
| Frozen calibration suite (PR10), hash `404e288068a7b012a69b858519817318da00239f0d4a76c4d5ba69a8a86dc3b8` recorded before counted runs | 8/8 scenarios, 3 identical runs, agreement **1.0000** |
| Breach simulation, PR5 protocol (200 seeds) | New rule: certified 0/200, breaches 0 — criterion **VACUOUS**, reported as such. Old rule: certified 120/200, breached 108 → **90.0%** |
| Breach simulation, attainable protocol (200 seeds, n=1500) | New rule: certified 200/200, breached 6 → **3.0%** (tolerance δ+3σ = 0.0962) — PASS. Old rule: breached 93 → 46.5% |
| Pinned PR5 regression | v0.1 FAILS (threshold 0.8842665555254468, guarantee claimed); PR10 rejects it |
| Frozen 44-scenario suite (PR11) | Protocol hash UNCHANGED from v0.1 (`76faee69bda5f1013f26dcb0b7fa0ac5b3b56ecc68a7d5f00ba2f8b3bf47367d` — the suite never changed; the runner was unified); 3 identical runs, agreement **1.0000** (44/44), per-spec all 1.0 |
| Real-batch conformance (PR11) | 18 real postings through the production Cascade only: every record non-null `policy_hash` + `spec_hash`, shadow actions None, 0 audit violations |
| Frozen 18-posting regression suite (PR12) | Hash `a6dec9496e5a8248799410da334099421b651571b2a3c9d2ea76b77f8fa56e31` frozen before counted runs; 15 LABELED counted (3 AMBIGUOUS excluded); 3 identical runs, **15/15, agreement 1.0000**; all 6 known misses flip. **Regression/acceptance gate only — never a risk certification** |
| Full suite on the v0.2 integration head | **177 passed** (run 1, live tree); fresh-checkout run 171 passed + 6 artifact-gated skips (= 177 with artifacts present), 0 regressions |

### Formal properties (v0.2)

**P7 — Clopper–Pearson soundness (PR10, Hypothesis 500).** The bound
reproduces the pinned values exactly — (1, 31, 0.95) → **0.1441**,
(2, 34, 0.95) → 0.1738, (0, 30, 0.95) → 0.0950 — is monotone in
errors and confidence, and survived a brute-force adversarial check
(worst deviation −1.3e-14). **Holds.**

**P8 — Derived support floor is exact (PR10, Hypothesis 500).**
`min_support_for` returns the smallest zero-error certifying count:
59 @ 0.05/95%, 29 @ 0.10/95%, 90 @ 0.05/99%, 22 @ 0.10/90%. The
effective floor is `max(spec.min_support, derived)`. **Holds.**

**P9 — Fixed-sequence certification is sound (PR10, Hypothesis 500
+ 200-seed simulations).** Candidates are tested high → low at the
spec's confidence, stopping at the first failure; FWER is controlled
at δ for any ordering/dependence. Bonferroni over the same grid was
implemented, measured (0/200 certifications at PR5 settings —
vacuous), and rejected in favor of the fixed sequence. **Holds** on
the stated scope; the PR5-protocol criterion is vacuous (§5 table),
the attainable protocol is the non-vacuous evidence.

**P10 — Compiler certification is leakage-free (PR10).**
`promotion_gate` refuses certification sets intersecting the head's
training hashes, and refuses heads whose hashes are missing or
inconsistent with the training-hash commitment set at training time.
This replaces the v0.1 behavior, in which the gate graded a head on
its own 21 training examples. **Holds.**

**P11 — One cascade semantics (PR11, Hypothesis 500 vs a reference
semantics table).** Tier order; abstain/invalid/rejected escalation;
fallback dispositions; CHOICE action mapping; shadow records carry
action=None always and policy identity whenever they carry an
answer. **Holds** in active and shadow modes.

**P12 — The audit invariant bites (PR11).** A shadow record with a
non-null action, an accepted record without a policy hash, or an
ALLOW/BLOCK record without a policy hash is a violation, with three
named exceptions inside the logic: `fail-open-allow` (P2),
`hard-terminal-accept`, `policy-less-disposition` (scoped to the
spec's own fallback). The PR11 adversarial pass then tightened the
exceptions themselves (scoped to the answer-producing attempt;
rejected attempts can never produce an acceptance) — 7 findings,
all fixed with regression tests, 8 probes dropped. **Holds.**

**P13 — Cascade/reference agreement, unified (PR11).** The eval
runner is a thin adapter over the production Cascade; agreement is
44/44 by construction and verified over the frozen suite. For the 6
historically divergent access.review cases the reference runner's
action mapping won (an accepted answer naming an action maps to
itself for CHOICE specs); for acceptance modeling, production's
Policy won.

**P14 — Job-vertical constraints (PR12, Hypothesis 300 ×3).**
Normalization invariance (hyphens/case/spacing never change a
score); salary-floor step + pairwise monotonicity; constraint
soundness (below-floor, over-band, and excluded postings hard-rule
to exactly 0.0 at any scorer output). **Holds.**

### What is NOT verified (v0.2 additions)

- The PR5-protocol breach criterion for the new rule is vacuous,
  not passed (see §5 table).
- The 18-posting suite certifies nothing about risk (regression
  gate only). Certification on real traffic waits on a real labeled
  outcomes dataset (v0.3 plan, M3).
- Two A3 label interpretations await the owner's ruling — the
  salary floor on straddling bands and the years at-cap case; the
  3 affected postings are AMBIGUOUS and excluded from counting.
- The eval adapter's accept-config precedence differs from the v0.1
  reference on one config shape (both keys present): the
  type-matching key wins under production Policy semantics. The
  frozen suite never carries both keys (verified).
