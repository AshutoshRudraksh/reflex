# PR8 — Integration: cross-PR composition proofs + CLI demo

**Branch:** `pr8-integration`
**Design doc:** S3 (dependency direction), S8 (local developer path)

## What it does
- `reflex/core/__init__.py` now exports `Policy` and `Cascade` alongside
  the PR1 contracts.
- `tests/test_integration.py` — the composition proofs the parallel build
  required:
  1. The production `Cascade` reproduces the frozen eval suite's expected
     action for all 30 scenarios of the two specs whose accept semantics
     align (job.relevance, spend.approval) — the core cascade and PR7's
     reference runner agree exactly.
  2. PR5's `fit_policy` dict constructs a `Policy` unchanged
     (`Policy(**fit.policy)`), the fitted policy drives the cascade, and
     records carry the policy's content hash.
  3. Cascade records over the frozen suite pass PR4's `audit_records`
     with zero violations and persist through PR3's `Store`.
- `reflex demo` CLI subcommand runs the job-watcher MVP end to end.

## Known seam (recorded, not hidden)
access.review is excluded from test 1: the eval runner maps action-named
choice answers to themselves, while the production Policy maps any
accepted answer to `action_on_accept`. Both behaviors are documented in
their PRs; unifying them is a policy-schema decision for the next round,
not an integration bug.

## Test evidence
`pytest tests/test_integration.py -q` → **3 passed**. Full suite after
merge recorded in PR-INDEX.md.
