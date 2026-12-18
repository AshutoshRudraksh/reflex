# PR7 — Eval harness (frozen golden scenarios, hashed protocol, repeated runs)

Design doc section: **S7 (evaluation protocol)**.

## What this builds

- `reflex/eval/backends.py` — `ScriptedBackend`, a deterministic Backend
  driven by a lookup table keyed on `state["case"]`: an entry is
  `(answer, score)` or `("abstain", reason)`; an unknown case abstains
  with `"unscripted case"`. Rules + scripted suffice; no KeywordBackend.
- `reflex/eval/runner.py` — the **reference implementation** of the design
  doc S3 cascade path over the PR1 contracts. `reflex.core.cascade` /
  `reflex.core.policy` are built in a parallel PR and absent here; the
  core cascade must match this runner's observable behaviour on the
  frozen suite: tiers in spec order, abstention moves on, answers checked
  with `validate_answer` (invalid answers discarded), stop at the first
  valid answer, `metadata["hard"]` results are terminal BLOCK, acceptance
  from the per-spec accept config (`accept_min_score` for score specs,
  `accept_answers` for choice/boolean), action = hard -> block,
  accepted -> allow (an action-named choice answer maps to itself),
  otherwise ask (DEFER).
- `reflex/eval/harness.py` — `load_suite` / `run_suite` / `protocol_hash`.
  `EvalReport` (pydantic) carries per-scenario outcomes plus overall,
  per-spec, and per-subgroup agreement and selective stats for
  job.relevance. No clocks feed any comparison; latencies are excluded
  from outcome equality.
- `evals/` — the frozen golden suite: 44 scenarios across 3 specs
  (job.relevance 18, access.review 14, spend.approval 12), 8 adversarial
  scenarios (strong signal + blocked location/family; valid ticket + MFA
  with a blocked-user role; extreme/negative spend amounts), specs and
  rules in `specs.json`, scripted tables in `scripted.json`, accept
  config in `accept.json`, and the frozen protocol in `PROTOCOL.md`
  (any change to the four hashed files = a new protocol version).
- `evals/run_evals.py` — hashes the protocol files, runs the suite 3
  times, asserts all three reports identical in outcomes, writes
  `evals/results/latest.json` (committed below from a real run).

## Verification (raw)

Pytest summary line:

```
16 passed in 0.59s
```

(11 pre-existing PR1 tests + 5 new in `tests/test_eval_harness.py`:
suite size/adversarial floor, hard-rule scenarios at 100%, full-suite
agreement >= 0.95 with failing ids in the assert message, run-to-run
determinism, protocol hash sensitivity to a mutated scenario file.)

`run_evals.py` stdout:

```
protocol_hash: 76faee69bda5f1013f26dcb0b7fa0ac5b3b56ecc68a7d5f00ba2f8b3bf47367d
runs: 3 (all outcomes identical)
scenarios: 44/44 passed
agreement_rate: 1.0000
per_spec: {"access.review": 1.0, "job.relevance": 1.0, "spend.approval": 1.0}
per_subgroup: {"adversarial": 1.0, "ambiguous": 1.0, "clear-match": 1.0, "clear-mismatch": 1.0}
selective[job.relevance]: coverage=0.2778 selective_risk=0.0000 allows=5/18
```

## Headline numbers

- **Protocol hash:** `76faee69bda5f1013f26dcb0b7fa0ac5b3b56ecc68a7d5f00ba2f8b3bf47367d`
- **Agreement:** 1.0000 (44/44 scenarios), 1.0 in every spec and subgroup.
- **Selective (job.relevance):** coverage 0.2778 (5 allows of 18),
  selective risk 0.0000 (no allow whose expected action was not allow).

**Benchmark-checklist caveat:** the scripted backend is an oracle
stand-in, so these numbers measure contract/cascade correctness — tier
order, validation, hard-rule terminality, acceptance thresholds, action
mapping — **not model quality**. The suite is single-machine, in-process,
and deterministic by construction; no latency or throughput claim is
made. See `evals/PROTOCOL.md`.
