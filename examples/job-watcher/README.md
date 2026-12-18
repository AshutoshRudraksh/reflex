# Job watcher — Reflex's first vertical (design doc S8)

A generic software-engineering / applied-AI job watcher. It scores
synthetic job postings against a generic profile (`profile.json` — no real
person's data, fictional companies only) and produces one
`DecisionRecord` per posting.

## What it demonstrates

- One `DecisionSpec` (`job.relevance`, score in [0, 1], risk target 0.10,
  fallback defer, `min_support` 10) running unchanged across backend
  configurations.
- A two-tier local cascade: hard **rules** first (location outside the
  allowed set, or family outside the target families, decides 0.0), then a
  deterministic **local keyword scorer** (`local_backend.py`: family match
  0.35, location 0.20, skill overlap up to 0.35, seniority adjustments).
- **Shadow mode**: every posting appears in the ranked review list;
  shadow mode never suppresses anything.
- Outcome joining and a risk/coverage report at the 0.6 accept threshold:
  coverage, selective risk (an accepted decision whose labeled outcome is
  negative is an error), mean latency, and total cost ($0 — fully local).
  Postings without an outcome in `data/outcomes.json` are counted as
  **unlabeled** and excluded from selective risk.
- Replay determinism: the same posting evaluated twice yields identical
  answers.

## How to run

```sh
python examples/job-watcher/run.py            # records -> /tmp/job-watcher-records.jsonl
python examples/job-watcher/run.py --out /path/to/records.jsonl
python -m pytest tests/test_job_watcher.py -q
```

## Note on the evaluation loop

`evaluate.py` is a small local loop that mirrors the design doc S3
execution path (tiers in order, validate answers, stop at the first valid
answer, build `DecisionRecord`s) directly against the PR1 Backend
contract, because `reflex.core.cascade` / `reflex.core.policy` are built
in a parallel PR. When integrated, this example adopts the core cascade
and the local loop is removed.

## Acceptance-test mapping (S8)

| Acceptance test | Where |
|---|---|
| Same DecisionSpec runs unchanged across two backends | `tests/test_job_watcher.py::test_same_spec_runs_unchanged_across_two_backend_configurations` (rules+local and local-only; schema-valid records for every posting) |
| Shadow mode cannot suppress a posting | `test_shadow_mode_cannot_suppress_a_posting` |
| Every result links to an outcome or an explicit unlabeled state | `test_every_record_links_to_an_outcome_or_unlabeled_state` |
| Replay reproduces answers | `test_replay_determinism` |
| Removing a (paid) backend leaves a functioning local workflow | `test_removing_rules_backend_leaves_functioning_local_workflow` (local-only run completes, all records valid, scores in [0, 1]) |
| Report shows risk, coverage, latency, cost | `run.py` report section |
