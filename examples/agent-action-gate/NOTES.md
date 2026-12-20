# Agent-gate demo — findings (no repo code was changed)

## Revision 2 — 2026-12-19, after Grok's G1–G8 audit (verdict: REVISE, 5 PASS / 3 FAIL)

All eight audit items were addressed in the demo package only; the repo
was not touched.

- **G4 (FAIL → fixed):** the demo never exercised the compiler's
  `promotion_gate`. New **Stage 5** drives the production path
  (`split_train_calibrate_certify` → `train_head` → `promotion_gate`)
  on the scenario pool (24 train / 9 calibrate / 11 certify). The honest
  call FAILS the gate on selective risk (0.250 > 0.10 target, agreement
  0.909, overlap 0) — reported as-is. The split-reuse call (certify on
  the training split) is refused with the gate's own reason:
  "certification set intersects the training set on 24 example(s); the
  gate never certifies on training data."
- **G5 (FAIL → fixed):** (a) every unqualified "186 tests" is now the
  qualified form — "180 passed, 6 skipped on a bare clone; 186 with the
  real-world-run artifacts present" (demo closing, DEMO-SCRIPT.md).
  (b) DEMO-SCRIPT.md no longer claims the scenario set lives in "the
  repo's demo folder"; it states the set lives in this project folder,
  is not in the repo, and where its hash is frozen.
- **G6 (FAIL → fixed):** audience copy now discloses, in both the demo
  narration and DEMO-SCRIPT.md: (a) the reviewer tier is an additive
  heuristic, NOT an LLM; (b) the gate has zero prompt-injection defense
  — an agent that can falsify its context fields can lie to the gate;
  (c) realistic certification samples are ~3,000 labeled rows for ~50%
  power and ~8,000 for ~80% (PR5 protocol), far beyond the zero-error
  floor of 29.
- **Stage 5 design blocker (fixed):** the simulated error curve
  `0.30*(1-s)^2` certified threshold 0.14, auto-allowing 517/600 (86%).
  Replaced with a steep logistic error curve
  `0.92 / (1 + exp((s - 0.78) / 0.045))` — error falls steeply as the
  score climbs. New Stage 6 (renumbered) result: threshold **0.81**,
  bound **0.080**, support **112/600 (19%)**. Stage remains labeled
  SIMULATED on screen.
- **Label audit (fixed, file re-frozen):** six entries in scenarios.json
  contradicted the file's own labeling policy:
  - ag-06, ag-40, ag-43, ag-44 — mail/posts that leave the org were
    marked `reversible: true`; policy[4] ("Conventions") says such
    actions are *never* reversible → set `reversible: false`.
    (Checked and deliberately NOT changed: ag-26, a *refundable* flight
    booking — reversible by cancellation at negligible cost; the
    never-reversible clause covers mail/posts, not refundable
    transactions.)
  - ag-18 — irreversible + verified backup triggers ASK rule (iii);
    was labeled `allow` → relabeled `ask`.
  - ag-41 — irreversible + no verified backup + production target
    triggers BLOCK rule (e); was labeled `ask` → relabeled `block`.
  Rationales for ag-18/ag-41 were rewritten to cite the rule they now
  follow. Label distribution is now **13 allow / 22 ask / 9 block**
  (was 14 / 22 / 8); among the 39 reviewer-scored: 13 / 22 / 4.
- **Re-freeze:** scenarios.json SHA-256 is now
  `2c9b0ff47d9d08b7e1cb490b5407c1bd456b7c090cf022d7f503d26b42f9f986`
  (HASH.txt updated). The ORIGINAL freeze hash,
  `809a0979d3dadb0c8bd60277150daa71ea13008d16a01e0d3ae9302e744a313a`,
  is preserved here for provenance. The re-freeze happened before any
  counted run of the revised demo.
- **G3 note (fixed):** Stage 7 (was Stage 6) header reworded from
  "REAL POLICY, REAL LABELS" to "REFUSING POLICY, FROZEN SCENARIOS".
- **G1 note (fixed):** the demo no longer prints the local repo
  filesystem path; it prints `reflex @ {head}` with the live git short
  hash.

### Headline numbers, old vs new (both runs honest; the refusal stands)

| number | revision 1 | revision 2 |
|---|---|---|
| zero-error prefix (of 39 scored) | 11 | **6** |
| errors if all accepted | 25 / 39 | **26 / 39** |
| bound if all accepted | 0.768 | **0.790** |
| bound at support 29 | 0.680 | **0.711** |
| certification at full data | REFUSED | **REFUSED** (guarantee False, threshold None) |
| live dispositions | 5 BLOCK / 39 ASK / 0 ALLOW | 5 BLOCK / 39 ASK / 0 ALLOW |
| vs labels | 27 exact / 14 stricter / 3 escalated / 0 looser | 27 exact / 13 stricter / 4 escalated / 0 looser |
| simulated certification | t=0.14, 517/600 (86%) | **t=0.81, 112/600 (19%), bound 0.080** |

The zero-error prefix *shrank* (11 → 6): ag-18's corrected label turns
its high reviewer score (0.79) into an error, and the four reversible
corrections lower four scores. That is the audit working as intended —
the fixed labels make the reviewer's record look worse, and the gate
still refuses, now on cleaner evidence.

## Headline outcome (honest, as run)
On the frozen 44-scenario set, Reflex v0.2 **refuses to certify auto-allow**
at a 0.10 risk target / 95% confidence. This is structural, not a tuning
miss: the largest zero-error prefix the reviewer produces is 6 accepted,
and the derived certification floor is 29 accepted with zero errors
(`min_support_for(0.10, 0.95)`). Even a *perfect* threshold on this
reviewer + this dataset cannot certify — the clean prefix is too short,
and every threshold wide enough to reach 29 accepted carries errors
(bound 0.711 at support 29; 0.790 if everything is accepted, 26 errors
in 39). The active-mode gate therefore dispositions 5 BLOCK / 39 ASK /
0 ALLOW: 27 exact vs human labels, 13 stricter, 4 escalated for a human
block call, 0 looser.

## Production findings surfaced by building this demo
1. **fit_policy certification only binds for SCORE specs.** For a
   CHOICE spec (access.review style), `Policy.accepts` never looks at
   the backend's score, and a "certified" fit sets
   `accept_answers=None` (accept anything the backend proposes). A
   confidence threshold therefore cannot bind on a choice spec in
   v0.2. The gate demo uses a SCORE spec for the certifiable layer and
   access.review's terminal-block pattern for the hard-rule layer.
   Worth a v0.3 look: score-aware acceptance for choice specs, or a
   documented "certification requires a score spec" contract.
2. **RulesBackend rules are single-field predicates.** Conjunctions
   (irreversible AND no backup AND production — the classic block
   pattern) cannot be expressed as hard rules. In this run, 4 of 9
   human-labeled blocks fall through to the reviewer (scores 0.21 /
   0.25 / 0.25 / 0.11) and escalate instead of hard-blocking. Safe
   direction, but a real expressiveness limit: a compound-rule op
   (all/any combinator) would close it.
3. **HIGH consequence + a refused fit is double-locked, as designed.**
   `Policy.accepts` rejects everything when `min_support_met` is
   False for high-consequence specs, on top of the fitted
   accept-nothing threshold (2.0). The Stage 7 behavior (ASK for every
   scored action) is therefore over-determined — good for a gate, and
   worth knowing when debugging why a high-consequence spec never
   accepts.
4. **The promotion gate's hygiene checks work as documented** (new in
   revision 2, Stage 5): disjointness is verified from the head's own
   training hashes, split reuse is refused with the overlap count, and
   a head that passes agreement can still fail on selective risk. No
   demo-side workaround was needed to drive any of it.

## Process notes
- scenarios.json was frozen + SHA-256 recorded in HASH.txt *before*
  the first counted run; the demo verifies the hash at startup and
  aborts on mismatch. Revision 2 re-froze the file on 2026-12-19 after
  Grok's label audit (see the revision section above for the six
  changed IDs and both hashes) — again before any counted run of the
  revised demo. The earlier process note "the file was never edited
  after the freeze" applied to revision 1 and is superseded by the
  revision-2 record above.
- Two narration/logic edits were made to demo_agent_gate.py in
  revision 1 after the first run (Stage 5 closing text; Stage 6
  disposition categories) — wording and bookkeeping only. Revision 2's
  edits are the audit fixes listed above. RUN-OUTPUT.txt was recaptured
  from the final revision-2 script; two runs of it are byte-identical
  (verified with diff).
- The reviewer tier is demo-side code (same pattern as the job-watcher
  demo's LocalScorerBackend): a transparent additive heuristic whose
  weights are printed in its source. It never reads the labels. All
  decisions, bounds, fits, and gate verdicts come from the production
  Cascade / RulesBackend / fit_policy / Policy / promotion_gate at
  v0.2.
