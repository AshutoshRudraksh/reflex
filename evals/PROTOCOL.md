# Reflex Eval Protocol v1 (FROZEN)

Design doc S7. This protocol defines how the Reflex decision runtime's
cascade behaviour is measured against the golden suite in this directory.

## What the suite measures

The suite runs 44 frozen scenarios across three DecisionSpecs through the
reference cascade (`reflex/eval/runner.py`, the reference implementation of
the design doc S3 path that `reflex.core.cascade` must match):

- **job.relevance** — score spec (0..1), tiers rules -> scripted,
  accept at score >= 0.6. Hard rules block out-of-scope locations and role
  families before any score is considered.
- **access.review** — choice spec ([allow, ask, block]), tiers
  rules -> scripted, all three answers acceptable. A hard rule blocks
  `blocked-user` regardless of any other field; multi-field logic
  (resource x MFA x ticket) lives in the scripted table because rule ops
  are single-field only.
- **spend.approval** — boolean spec, scripted tier only, only `True` is
  acceptable; `False` or an abstention escalates (ask).

Per scenario the harness records the answer and action the cascade
produced, whether each matches the frozen expectation, and aggregates:
overall agreement, per-spec agreement, per-subgroup agreement
(clear-match / clear-mismatch / ambiguous / adversarial), and selective
statistics for job.relevance (coverage = allow share; selective risk =
among allows, the share whose expected action was not allow).

## Freeze rule

`scenarios.json`, `scripted.json`, `specs.json`, and `accept.json` are
FROZEN. Their combined SHA-256 (see `reflex.eval.harness.protocol_hash`,
files hashed in that order, name-prefixed) is the **protocol hash**,
recorded in `results/latest.json`. Any change to any of the four files —
a scenario, an expectation, a scripted entry, a spec, a rule, an accept
threshold — produces a new protocol hash and is therefore a **new protocol
version**. Results are only comparable within one protocol hash. Changing
an expectation to make a failing run pass is a protocol change, never a
fix; fixes land in the runner/cascade implementation.

## How runs repeat

`run_evals.py` runs the suite **3 times** and asserts all three reports
are identical in per-scenario outcomes before writing
`results/latest.json`. The suite is deterministic by construction: the
scripted backend is a lookup table, the rules backend is pure, and no
clock feeds any comparison (latencies are recorded on attempts but
excluded from outcome equality).

## Benchmark-checklist notes (what limits the numbers)

- The scripted backend is an **oracle stand-in**, not a model. Agreement
  measures **contract/cascade correctness** — tier order, validation,
  hard-rule terminality, acceptance thresholds, action mapping — and says
  nothing about model quality. A 100% score here would not mean a real
  backend decides well; it means the runtime routes and disposes of
  answers per the contract.
- Single machine, in-process, no network, no concurrency: no latency or
  throughput claim is made or implied.
- Deterministic by construction: repeated runs cannot disagree unless the
  implementation or a frozen file changed, which is exactly what the
  3-run identity assertion and the protocol hash are there to catch.
- The golden expectations were authored with the suite; the adversarial
  subgroup (>= 6 scenarios) exists to catch the plausible failure mode of
  a strong downstream signal overriding a hard rule.
