# PR5b — Compiler: local head + promotion gate

**Branch:** `pr5b-compiler`
**Design doc:** S3 (compiler), S4 (compile stage + compilation gate)

## What it does
- `reflex/compiler/head.py` — `train_head` fits a deterministic token
  log-odds scorer (naive-Bayes style, Laplace-smoothed, stdlib only) over
  state fields; `LocalHead` is frozen and content-hashed; `LocalHeadBackend`
  exposes the head through the standard Backend contract (tier "local").
- `reflex/compiler/gate.py` — `promotion_gate`: on a frozen set, the head
  must reach the required agreement, keep selective risk at the operating
  threshold within the risk target, and accept a non-zero share; every
  failure is returned as a named reason.

## Test evidence
`pytest tests/test_compiler.py -q` → **4 passed**. On the job-watcher
labeled set (21 outcomes), the trained head separates the classes
perfectly (min positive score > max dismissed score), the gate passes
the trained head and rejects a two-example head, backend answers validate
against the spec, and training is deterministic (identical content hash).

## Simplifications
The head is a transparent baseline, not the open-weight System One model
of the design doc's later phases; it exists to prove the compile → gate →
serve-through-the-same-contract path end to end.
