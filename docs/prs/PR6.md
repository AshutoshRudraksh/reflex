# PR6 — Job-watcher MVP (first vertical)

**Branch:** `pr6-job-watcher`
**Design doc:** S8 (job watcher MVP), with the execution path mirroring S3

## What it does

- `examples/job-watcher/spec.py` — `build_spec(mode)` returns the
  `job.relevance` DecisionSpec (v1.0.0, score type, range (0, 1),
  risk_target 0.10, tiers ["rules", "local"], fallback defer,
  consequence low, min_support 10), plus the hard rules: location
  `not_in` the profile's allowed locations → 0.0 (hard), and family
  `not_in` the profile's target families → 0.0 (hard).
- `examples/job-watcher/profile.json` — a generic software-engineering /
  applied-AI profile (target families, locations, skills, min level mid).
  No real person's data anywhere in this PR.
- `examples/job-watcher/local_backend.py` — `LocalScorerBackend`
  ("local-keyword" v1.0.0, tier "local"): deterministic weighted overlap
  (family in title 0.35, location allowed 0.20, skill overlap up to
  0.35; staff/principal titles capped at 0.20, senior −0.10 floored at
  0). The answer IS the relevance score, so `BackendResult.score` equals
  the answer. Cost 0; abstains when title or description is missing.
- `examples/job-watcher/data/postings.json` — 24 synthetic postings from
  fictional companies: clear matches, clear mismatches (wrong location,
  wrong family, staff/principal level), and ambiguous middle cases.
- `examples/job-watcher/data/outcomes.json` — labels for 21 of the 24
  postings (saved | dismissed | applied | interview; positive =
  saved/applied/interview). The other 3 are explicitly unlabeled.
- `examples/job-watcher/evaluate.py` — a small self-contained evaluation
  loop mirroring S3 against the PR1 Backend contract (tiers in spec
  order, `validate_answer` per attempt, stop at first valid answer, one
  DecisionRecord per posting). It exists because
  `reflex.core.cascade` / `reflex.core.policy` are built in a parallel
  PR; the example adopts the core cascade when integrated, as noted in
  the example README.
- `examples/job-watcher/run.py` — runnable end to end
  (`python examples/job-watcher/run.py [--out PATH]`, records default to
  a tempfile-dir JSONL path): evaluates all postings in SHADOW mode,
  prints the full ranked review list (shadow never suppresses), and
  prints coverage / selective risk at the 0.6 accept threshold, mean
  latency, and total cost.
- `tests/test_job_watcher.py` — the five S8 acceptance tests: same spec
  unchanged across two backend configurations with schema-valid records
  for every posting; shadow mode cannot suppress a posting; every record
  links to an outcome or an explicit unlabeled state; replay
  determinism; removing the rules backend leaves a functioning
  local-only workflow.

## Test evidence

Raw pytest summary line (`python -m pytest tests/ -q` from worktree root):

```
16 passed in 0.55s
```

(11 PR1 tests + 5 new job-watcher tests; no PR1 files or tests edited.)

## End-to-end evidence

Raw stdout of an actual run of
`python examples/job-watcher/run.py --out /tmp/job-watcher-records.jsonl`:

```
job-watcher review list (mode=shadow, spec=job.relevance v1.0.0)
0.90  p001  Software Engineer @ NovaForge (New York)
0.80  p002  Applied AI Engineer @ HelioWorks (San Francisco)
0.80  p003  AI Engineer @ Quantica Labs (Remote)
0.80  p013  Senior Software Engineer @ FernSystems (San Francisco)
0.75  p004  Full Stack Engineer @ BrightLedger (Seattle)
0.70  p006  Applied AI Engineer @ FernSystems (New York)
0.70  p021  Software Engineer @ HelioWorks (New York)
0.70  p022  Full Stack Engineer @ BrightLedger (Seattle)
0.65  p005  Software Engineer @ CloudMosaic (Remote)
0.65  p017  Full Stack Engineer @ ShopHarbor (New York)
0.60  p014  Senior Applied AI Engineer @ CloudMosaic (Seattle)
0.60  p018  AI Engineer @ FernSystems (San Francisco)
0.55  p019  Software Engineer @ CloudMosaic (Remote)
0.55  p024  Senior Software Engineer @ NovaForge (Remote)
0.20  p011  Staff Software Engineer @ HelioWorks (New York)
0.20  p012  Principal AI Engineer @ Quantica Labs (Remote)
0.00  p007  Software Engineer @ DesertPeak (Austin)
0.00  p008  AI Engineer @ Lakefront AI (Chicago)
0.00  p009  Product Manager @ NovaForge (New York)
0.00  p010  Data Analyst @ BrightLedger (Seattle)
0.00  p015  Software Engineer @ RockyView (Denver)
0.00  p016  UX Designer @ DesignNest (Remote)
0.00  p020  Applied AI Engineer @ ThamesAI (London)
0.00  p023  Marketing Manager @ ShopHarbor (New York)
report
decisions: 24
labeled: 21
unlabeled: 3
accepted (labeled, threshold 0.6): 12
coverage: 0.5714
selective risk: 0.1667
mean latency ms: 0.007
total cost: 0.00
records written: /tmp/job-watcher-records.jsonl
```

Ranked list size 24 (all postings, shadow mode), coverage 0.5714,
selective risk 0.1667 at threshold 0.6. The selective risk above the
spec's 0.10 target is honest output of the keyword scorer on synthetic
data (two accepted postings are labeled dismissed: a senior-titled role
and a front-end-only full-stack role) — it is reported, not tuned away.
