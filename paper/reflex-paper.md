# Reflex: A Decision Runtime with Certified Risk

## Compiling Repeated Judgments into Cascades That Can Refuse to Certify

**Ashutosh Rudraksh**
Working paper — December 20, 2026. Repository-only for now (no external submission).

---

## Abstract

Automated systems increasingly make the same judgment thousands of times —
screening, routing, gating agent actions — yet they ship with no
finite-sample statement about how often the judgment is wrong. Accuracy
measured on a held-out set is a plug-in estimate: it certifies nothing, and
at the support sizes typical in practice its exact confidence bound can be
three times the risk target it appears to meet. We present Reflex, a
backend-agnostic decision runtime that compiles a repeated judgment into a
tiered cascade (deterministic rules, a local statistical head, LLM
backends) whose decision policy carries a *certified* risk bound — or an
explicit refusal to certify when the evidence cannot support one.
Certification uses fixed-sequence testing in the Learn-then-Test style:
candidate thresholds are tested from conservative to permissive against a
one-sided Clopper–Pearson upper bound, stopping at the first failure, with
support floors derived from the bound itself. Promotion of a compiled head
is gated by the same bound, with train/calibrate/certify disjointness
verified from per-example hashes rather than trusted. In breach
simulations, the certified protocol breaches its risk target in 3.0% of
runs against 46.5% for the plug-in protocol it replaces; in a case study
gating 44 realistic proposed agent actions, the system's correct output was a refusal —
no policy could be certified at the stated terms, and none was. Reflex is
a systems and verification contribution: the mathematics is borrowed and
cited, and the paper states plainly what has not yet been shown.

## 1. Introduction

A growing share of consequential software behavior is a repeated judgment:
*is this posting worth applying to, is this agent action safe to run, does
this query need the expensive model?* These judgments are typically
implemented as a prompt, a threshold, or a small model, evaluated once on a
validation set, and then run at volume. The evaluation almost always
reports a point estimate — the empirical error rate among accepted
examples — and the point estimate is treated as a guarantee.

It is not one. Consider a policy fitted on 31 accepted examples with 1
error, against a risk target of 0.05. The plug-in estimate is 0.032, and
the policy "passes." The exact one-sided 95% Clopper–Pearson upper bound
on its risk is 0.1441 — nearly three times the target. This is not a
contrived example; it is the actual fit set of an early version of the
system described here, and a 200-seed re-run of that protocol breached its
target on 90.0% of the old rule's certifications under the PR10
measurement (108 of 120; independent held-out-300 variants measured
74.5–75.0% — different measurements, reported side by side in the
project record, never averaged). Any runtime that certifies policies on plug-in estimates will
routinely ship risk it claims to have excluded.

Reflex starts from the opposite requirement: **a decision policy ships
with a bound, or it does not ship.** The system compiles a repeated
judgment — specified declaratively as a decision spec — into a cascade of
increasingly expensive tiers, fits an acceptance policy on labeled
examples, and certifies that policy only when a distribution-free,
finite-sample upper bound on its selective risk clears the spec's risk
target at the spec's confidence. When no threshold can be certified —
because support is below the floor the bound itself implies, or every
candidate fails — the system says so, in those words, and the policy
accepts nothing autonomously.

Our contributions are systems contributions, and we scope them as such:

1. **A cascade compiler with policy-as-data.** The fitted policy is a
   versioned artifact carrying its acceptance threshold, certified risk
   bound, confidence, support, and a hash of its fit set. Escalation
   thresholds are set by the certification procedure, not by intuition.
2. **A certification protocol that can refuse.** Fixed-sequence testing
   with exact binomial bounds, support floors derived from the bound
   (59 examples at a 0.05 target and 95% confidence; 29 at 0.10/95%;
   90 at 0.05/99%), and vacuous outcomes reported as vacuous.
3. **Leakage-checked promotion.** Train, calibrate, and certify splits
   are disjoint by construction; the promotion gate verifies
   train/certify disjointness from the head's own per-example training
   hashes — failing closed when it cannot — checks a supplied
   calibration split for overlap, and decides on the same
   Clopper–Pearson bound as certification, never on the plug-in
   estimate.
4. **Deterministic, auditable operation.** Every decision is logged and
   replayable; identical reruns of frozen evaluation suites agree exactly
   (agreement 1.0000), and adversarial review findings — including the
   ones that indicted earlier versions of this system — are counted, not
   discarded silently.

Section 2 positions the work. Section 3 describes the runtime, Section 4
the certification protocol, and Section 5 the evidence: property tests,
breach simulations, frozen suites, and a case study in which refusal was
the correct output. Sections 6–7 cover limitations and future
work. The limitations are not boilerplate; two of them (no hosted LLM
backend evaluated yet, no real-world labeled dataset certified yet) bound
every claim in this paper.

## 2. Related work

**Risk control and selective classification.** Reflex's certification
frame follows risk-controlling prediction sets (Bates et al., 2021),
which calibrate set-valued predictions so expected loss is controlled at
a user-specified level with finite-sample guarantees, and Learn then Test
(Angelopoulos et al., 2025), which reframes calibration as multiple
hypothesis testing — the direct ancestor of our fixed-sequence protocol.
The abstention mechanism is selective classification: Chow's reject rule
(1970), the risk–coverage framework of El-Yaniv and Wiener (2010), and
Geifman and El-Yaniv's (2017) selective classification with a
high-probability finite-sample guarantee (SGR) via a binomial bound, and
their SelectiveNet (2019), which learns the selection function jointly
with the predictor. Conformal risk control (Angelopoulos et al., 2024)
generalizes the RCPS frame to arbitrary monotone losses, and conformal
language modeling (Quach et al., 2024) applies conformal calibration to
LLM generation with quality guarantees. We
claim no novelty against any of these: declining to certify on a failed
bound, and the support-floor inversion of the binomial bound, are standard
in this literature. The exact bound itself is Clopper and Pearson's
(1934). Conformal prediction (Angelopoulos and Bates, 2023; Vovk et al.,
2005) is background and motivation — Reflex computes no nonconformity
scores and no prediction sets, and we flag the distinction because the
vocabulary is often conflated.

**Cascades and routing.** LLM cascades are well studied as a cost
optimization: FrugalGPT (Chen et al., 2023) learns which model
combinations to query per input; RouteLLM (Ong et al., 2025), AutoMix
(Aggarwal et al., 2024), and Hybrid LLM (Ding et al., 2024) route between
models of different cost and capability; Dekoninck et al. (2025) unify
routing and cascading. These systems optimize expected cost and accuracy
empirically; none certifies a per-policy risk bound. Two recent works
close much of that gap and are the direct prior art for ours: Conformal
Cascade (Dou et al., 2026) gives distribution-free, finite-sample
accuracy guarantees for multi-tier LLM inference, and Compositional
Conformal Risk Control (Sun et al., 2026) decomposes risk budgets across
the stages of an LLM cascade and certifies stage-wise contributions on
held-out data. Reflex differs in target and in emphasis: its cascades
terminate in *actions* (allow, ask, block) for agent systems, not only in
answers; its certified object is a versioned, hash-bound policy artifact
inside a runtime with idempotency, deadline propagation, and an audit
log; and refusal to certify is a shipped, user-visible behavior of the
system rather than a failed experiment. One concession is owed in the
other direction: both of those works certify *compositional* bounds
across cascade tiers, while Reflex currently certifies a single policy's
acceptance threshold — tier composition is operational, not yet
certified (Section 6).

**Calibration.** Local-head probabilities are calibrated by temperature
scaling (Guo et al., 2017), fitted leave-one-out with the temperature
constrained to T ≥ 1.0. Every fit reports Brier score (Brier, 1950) and
expected calibration error (10-bin, after Naeini et al., 2015) alongside
its bound; since the gate fix
described in Section 4, these metrics are attached to every FitResult
rather than computed only in tests.

| System | Setting | Guarantee | Tier composition | Certified object |
|---|---|---|---|---|
| FrugalGPT (2023) | LLM API routing | Empirical only | — | — |
| SGR (2017) | Selective classification | Finite-sample, high-probability | — (single model) | Classifier + selection threshold |
| Conformal Cascade (2026) | Multi-tier LLM inference | Distribution-free, finite-sample | Yes — bound composed across tiers | End-to-end cascade accuracy |
| CompCRC (2026) | Multi-stage LLM cascades | Conformal risk control, stage-wise | Yes — stage-wise risk budgets | Stage and end-to-end risk |
| Reflex | Agent actions and screening | One-sided Clopper–Pearson bound, fixed-sequence | Not yet — single policy | A versioned policy's acceptance threshold |

## 3. The Reflex runtime

**Decision specs and tiers.** A judgment is declared as a `DecisionSpec`:
the decision type, the score range, a risk target, a confidence level,
and a minimum support. The compiler turns labeled examples and the spec
into a cascade with up to four tiers: (T0) deterministic rules —
structured constraints evaluated exactly; (T1) a local statistical head
(log-odds over hashed features, Laplace-smoothed, temperature-calibrated)
trained on the user's own labeled history; (T2/T3) LLM backends behind a
single contract. A case is decided by the cheapest tier that can decide
it within the policy's terms, escalated when it cannot, and **abstention
is a first-class outcome** carrying a reason — never a silent fall-through
to the most expensive tier or to a default answer.

**Policy as data.** Fitting produces a policy artifact: acceptance
threshold, the certified `risk_bound` and `risk_confidence`, support, and
the content hash of the fit set. Policies are versioned and
hash-addressed; the audit log records which policy decided each case, so
any historical decision can be replayed against the exact artifact that
produced it.

**Runtime invariants.** The serving path is built for agent workloads:
idempotency keys are honored through the cascade (a retried evaluation
cannot double-execute), per-tier deadlines propagate with an explicit
`deadline_exceeded` abstention rather than a late answer, and audit and
idempotency stores are bounded (ring buffer and LRU caps, default 10,000
entries). These invariants are not decoration — the effectiveness pass
that introduced them (Section 5) also closed a cross-tenant idempotency
replay gap found in review, in which a cached response could bypass the
cascade's tenant and state checks.

## 4. Certification protocol

**Fixed-sequence bound testing.** Candidate acceptance thresholds —
those meeting the support floor — are tested from the most conservative
to the most permissive. Each test asks whether the one-sided
Clopper–Pearson upper bound on selective risk, at the spec's confidence,
is at most the spec's risk target. The sequence stops at the first
failure; the certified threshold is the last that passed. Fixed-sequence
testing controls the family-wise error rate at δ = 1 − confidence for any
ordering and any dependence between tests, so no multiplicity correction
and no monotonicity assumption is required. The known cost is power: a
noisy failure at a conservative threshold ends the sequence early. That
failure direction is safe — it certifies less, never more.

**Support floors, derived not chosen.** For zero observed errors, the
bound clears a target α at confidence 1 − δ exactly when support reaches
⌈ln δ / ln(1 − α)⌉ — 59 examples at α = 0.05, 95% confidence; 29 at
0.10/95%; 90 at 0.05/99%. Below the floor, certification is arithmetically
impossible, and Reflex reports the floor rather than rounding a small
sample into a guarantee.

**Splits and the promotion gate.** One labeled pool is split into train,
calibrate, and certify sets by seeded content hash — disjoint by
construction, stable across runs, independent of input order. A compiled
head is promoted only through the promotion gate, which (i) verifies from
the head's own per-example training hashes that the certification set
does not intersect its training data, failing closed when the head
carries no hashes or its hash list contradicts its commitment; (ii) when
given the calibration split, verifies it does not intersect the
certification set — a check that runs when the split is supplied, with
the report recording explicitly when it did not run; (iii) requires
agreement with the labels above a floor; and (iv) requires the
Clopper–Pearson upper bound on the head's
selective risk at the operating threshold to clear the risk target. An
earlier version of this gate used the plug-in estimate for (iv) while the
rest of the system certified by bound — an internal contradiction found
by adversarial review and fixed before this paper was drafted; the gate
and the fitter now apply one rule.

## 5. Evaluation

Verification results are from the public repository's record
(`VERIFICATION.md`, `EVALS.md`, `PR-INDEX.md`); the PR #2 probe numbers
are recorded in that PR's body, and the case study's demo package is
committed in the repository (`examples/agent-action-gate`). The full
suite on current `main` is 208 tests collected, 202 passed, 6 skipped
(the skips gate on off-repo real-world run artifacts).

**Verification record (repository):**

| Result | Value | Source |
|---|---|---|
| Bound soundness | Clopper–Pearson property tests pass (500 examples) | `VERIFICATION.md` |
| Breach simulation, attainable protocol | 3.0% breach (certified) vs 46.5% (plug-in) | `VERIFICATION.md` |
| Breach simulation, PR5 protocol | 0/200 certified — vacuous, reported as such | `VERIFICATION.md` |
| Evaluation suite | 44/44 scenarios, agreement 1.0000 | `EVALS.md` |
| Frozen regression suite | 15/15 labeled postings (3 AMBIGUOUS excluded) | `VERIFICATION.md` |
| Agent Action Gate | Certification refused on support; 5 BLOCK / 39 ASK / 0 ALLOW | `examples/agent-action-gate` |
| Full test suite | 208 collected, 202 passed, 6 skipped | `main` |

**Synthetic micro-benchmarks (PR bodies, secondary):**

| Result | Value | Source |
|---|---|---|
| LocalHead decision path | 32.1× faster | PR #1 |
| Cascade hot path | 11.9× faster | PR #1 |
| Numeric generalization probe | 0.5000 → 1.0000 accuracy (n = 200) | PR #2 |
| Noisy-text calibration | ECE 0.0358 → 0.0332; Brier flat (0.1058 → 0.1061) | PR #2 |

**Soundness of the bound.** The Clopper–Pearson implementation is
property-tested (Hypothesis, 500 examples) against its defining
coverage property.

**Breach simulations.** Under the original plug-in protocol, a 200-seed
simulation on an attainable configuration breached the risk target in
46.5% of runs; under the certified protocol the breach rate is 3.0%. On
the historical PR5 configuration, the certified protocol certifies in
0 of 200 runs — the support cannot carry the target — and Reflex reports
that outcome as vacuous rather than as a pass. We regard the vacuous
result as the more important of the two: it is the system declining to
manufacture a guarantee.

**Frozen suites and determinism.** A 44-scenario evaluation suite scores
agreement 1.0000 (44/44). A frozen 18-posting regression suite for the
job-screening vertical (content-hash-pinned before any counted run)
scores 15/15 on its 15 labeled postings across three identical runs,
agreement 1.0000; 3 postings marked AMBIGUOUS are excluded from counting.
We state explicitly, as the repository does, that this suite is a
regression and acceptance gate — it is not evidence of generalization.

**Case study: the Agent Action Gate.** Reflex was pointed at 44
realistic proposed agent actions (file writes, shell commands, external
sends, purchases), each labeled by a human — allow, ask first, or block —
with the labels frozen and hash-pinned before anything ran. Certification
was **refused**, on support: the accepted evidence never approached the
derived floor of 29 zero-error accepts for the spec's 0.10 target at 95%
confidence, so no bound could clear it. The gate's resulting behavior —
5 actions blocked outright, 39 escalated to a human, 0 auto-allowed; and
against the human labels: exact on 27 actions; stricter on 13, asking
where the label allowed; on 4 actions labeled block, the gate escalated
to a human — who makes the block call — rather than hard-blocking
itself; and looser on none. That is the system's thesis in miniature. A plug-in pipeline would
have reported a reassuring point estimate and allowed the actions. The
demo package — scenarios, freeze hash, and recorded output of three
byte-identical runs — is committed in the repository
(`examples/agent-action-gate`) and was independently re-run against the
v0.2 checkout before these numbers were used.

**Performance (secondary).** A profiling pass made the local head's
decision path 32.1× faster and the cascade hot path 11.9× faster
(n = 2,000 calls each; PR #1's benchmark table). A subsequent
effectiveness pass added log-scale numeric features and leave-one-out
temperature scaling: on a held-out numeric-generalization probe the local
head improved from 0.5000 to 1.0000 accuracy (n = 200), while noisy-text
accuracy was unchanged (0.8517), ECE improved slightly (0.0358 → 0.0332
at T = 1.2486), and Brier score was flat (0.1058 → 0.1061). We report
these for completeness; the paper's claims do not rest on them.

## 6. Limitations

1. **No hosted LLM backend has been evaluated.** The upper cascade tiers
   are exercised through scripted stand-ins; every certified number in
   this paper comes from the rules and local-head tiers.
2. **No real-world labeled dataset has been certified.** Certification
   evidence rests on a synthetic set (n = 1500) and frozen regression
   suites. The Agent Action Gate study is real usage but small (n = 44)
   and its outcome was a refusal, not a certification.
3. **The bounds assume i.i.d. data.** Distribution shift voids them;
   Reflex monitors drift (population stability index), but that check is
   heuristic and is not part of the guarantee.
4. **Certification is per-policy on frozen data.** It is a regression and
   acceptance discipline — a guarantee about the evaluated policy on its
   certification set, at the stated confidence — not a promise about
   future data.
5. **Certification is single-tier.** Bounds attach to one policy's
   acceptance threshold; Reflex does not yet compose bounds across
   cascade tiers the way Conformal Cascade or CompCRC do.
6. **The gate reads structured context fields and has no
   prompt-injection defense.** An agent that can falsify its own context
   fields can lie to the gate; field integrity must come from the
   harness around it. The promotion gate's calibration-overlap check is
   likewise opt-in: it runs when the calibration split is supplied, and
   the gate report records when it did not.
7. **Engineering maturity.** The HTTP API is a reference surface (policy
   registration is not yet schema-validated against the spec, replay
   traffic shares storage with live traffic), storage is single-process
   SQLite, and the repository runs no CI workflow yet.

## 7. Future work

The decisive experiment is clear: one real LLM tier and one real labeled
dataset (n ≥ 200), demonstrating refusal below the support floor and
valid certification above it, end to end. Beyond it: drift-triggered
recertification (a policy expires when its drift monitor fires, rather
than silently degrading), a hosted evaluation service so third parties
can certify policies against their own labeled sets, and additional
verticals beyond screening and action gating.

## References

- Aggarwal, P., Madaan, A., Anand, A., Potharaju, S. P., Mishra, S.,
  Zhou, P., Gupta, A., Rajagopal, D., Kappaganthu, K., Yang, Y.,
  Upadhyay, S., Faruqui, M. & Mausam (2024). "AutoMix: Automatically
  Mixing Language Models." arXiv:2310.12963 (NeurIPS 2024).
- Angelopoulos, A. N. & Bates, S. (2023). "Conformal Prediction: A
  Gentle Introduction." *Foundations and Trends in Machine Learning* 16,
  494–591. https://doi.org/10.1561/2200000101
- Angelopoulos, A. N., Bates, S., Fisch, A., Lei, L. & Schuster, T.
  (2024). "Conformal Risk Control." arXiv:2208.02814 (ICLR 2024).
- Angelopoulos, A. N., Bates, S., Candès, E. J., Jordan, M. I. & Lei, L.
  (2025). "Learn then Test: Calibrating Predictive Algorithms to Achieve
  Risk Control." *Annals of Applied Statistics* 19(2), 1641–1662.
  https://doi.org/10.1214/24-AOAS1998
- Bates, S., Angelopoulos, A. N., Lei, L., Malik, J. & Jordan, M. I.
  (2021). "Distribution-Free, Risk-Controlling Prediction Sets."
  *Journal of the ACM* 68(6), 1–34. https://doi.org/10.1145/3478535
- Brier, G. W. (1950). "Verification of Forecasts Expressed in Terms of
  Probability." *Monthly Weather Review* 78(1), 1–3.
- Chen, L., Zaharia, M. & Zou, J. (2023). "FrugalGPT: How to Use Large
  Language Models While Reducing Cost and Improving Performance."
  arXiv:2305.05176.
- Chow, C. K. (1970). "On Optimum Recognition Error and Reject
  Tradeoff." *IEEE Transactions on Information Theory* 16(1), 41–46.
- Clopper, C. J. & Pearson, E. S. (1934). "The Use of Confidence or
  Fiducial Limits Illustrated in the Case of the Binomial."
  *Biometrika* 26(4), 404–413. https://doi.org/10.1093/biomet/26.4.404
- Dekoninck, J., Baader, M. & Vechev, M. (2025). "A Unified Approach to
  Routing and Cascading for LLMs." arXiv:2410.10347 (ICML 2025).
- Ding, D., Mallick, A., Wang, C., Sim, R., Mukherjee, S., Ruhle, V.,
  Lakshmanan, L. V. S. & Awadallah, A. H. (2024). "Hybrid LLM:
  Cost-Efficient and Quality-Aware Query Routing." arXiv:2404.14618
  (ICLR 2024).
- Dou, Y., Lian, S. & Li, S. (2026). "Conformal Cascade:
  Distribution-Free Accuracy Guarantees for Multi-Tier LLM Inference."
  arXiv:2607.25018.
- El-Yaniv, R. & Wiener, Y. (2010). "On the Foundations of Noise-free
  Selective Classification." *Journal of Machine Learning Research* 11,
  1605–1641.
- Geifman, Y. & El-Yaniv, R. (2017). "Selective Classification for Deep
  Neural Networks." arXiv:1705.08500 (NeurIPS 2017).
- Geifman, Y. & El-Yaniv, R. (2019). "SelectiveNet: A Deep Neural
  Network with an Integrated Reject Option." arXiv:1901.09192
  (ICML 2019).
- Guo, C., Pleiss, G., Sun, Y. & Weinberger, K. Q. (2017). "On
  Calibration of Modern Neural Networks." arXiv:1706.04599 (ICML 2017).
- Naeini, M. P., Cooper, G. F. & Hauskrecht, M. (2015). "Obtaining Well
  Calibrated Probabilities Using Bayesian Binning." *AAAI 2015*.
- Ong, I., Almahairi, A., Wu, V., Chiang, W.-L., Wu, T., Gonzalez, J. E.,
  Kadous, M. W. & Stoica, I. (2025). "RouteLLM: Learning to Route LLMs
  with Preference Data." arXiv:2406.18665 (ICLR 2025).
- Quach, V., Fisch, A., Schuster, T., Yala, A., Sohn, J. H., Jaakkola,
  T. S. & Barzilay, R. (2024). "Conformal Language Modeling."
  arXiv:2306.10193 (ICLR 2024).
- Sun, Y., Wang, J., Liu, H., Huang, Z., Pei, T. & Long, S. (2026).
  "Compositional Conformal Risk Control for Multi-Stage LLM Cascades."
  arXiv:2611.11114.
- Vovk, V., Gammerman, A. & Shafer, G. (2005). *Algorithmic Learning in
  a Random World*. Springer.
