# Verification — Reflex v0.1

Verification spend order (PStack): empirical runs against the real
artifact first, formal verification where a property can be stated,
review last. Every claim below names its run.

## 1. Empirical runs

| Run | Command | Result |
|-----|---------|--------|
| Full test suite on `main` | `pytest tests/ -q` | **102 passed**, 1 cosmetic warning |
| Eval suite (counted run) | `python evals/run_evals.py` | 44/44 scenarios, 3 runs identical |
| Job-watcher end to end | `reflex demo` | 24 decisions, coverage 0.5714, selective risk 0.1667 (target 0.10 — missed, reported) |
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

**P6 — Cascade/reference agreement (PR8, exhaustive over the frozen
suite).** The production cascade reproduces the expected action on all
30 scenarios of the specs whose accept semantics align
(job.relevance, spend.approval). access.review is excluded by a
documented semantic difference (see PR8), not by a failure.

## 3. Calibration evidence (PR5 seeded simulation)

random.Random(7), n=600, fit 300 / held-out 300, risk target 0.05,
min support 30: fitted threshold 0.8843 (fit-set coverage 0.1033,
selective risk 0.0323); held-out selective risk **0.0588** at coverage
0.1133 — within the pre-registered tolerance (target + 0.03). Brier
0.1729, ECE 0.0328 on the full set. Drift: PSI flags a +0.3-shifted
score distribution and stays quiet on an identical one.

## 4. What is NOT verified

- No hosted backend (System One API, frontier LLM) is implemented;
  T2/T3 exist as contract + scripted stand-ins. Backend-semantics
  equivalence across real providers is unproven (design doc risk).
- The Backend protocol is synchronous in v0.1 (design doc shows async).
- access.review action semantics differ between Policy and the eval
  reference runner (PR8 write-up); unification is future work.
- The API's `policies:fit` endpoint registers caller-fitted policies;
  fitting itself lives in `reflex/calibration` and is not yet wired
  into the HTTP surface.
