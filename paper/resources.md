# Reflex paper — Step 1: resources & citations (v2, Dec 20, 2026)

v2 incorporates Grok's adversarial critique (Dec 20, 2026) after Muse
independently re-verified every load-bearing claim against CrossRef, arXiv,
and the code. Grok's Task 1 verdict (PR #2 merge): CONFIRMED. His Task 2/3
findings below were confirmed by Muse's own checks unless marked otherwise.

## A. Primary sources — methods Reflex uses (source of truth per method)

1. **Clopper & Pearson (1934)** — exact binomial confidence bounds.
   *Biometrika* 26(4), 404–413. DOI: 10.1093/biomet/26.4.404
   → One-sided upper bound on certified risk (`fit_policy`, PR10).

2. **Bates, Angelopoulos, Lei, Malik & Jordan (2021)** — RCPS.
   "Distribution-Free, Risk-Controlling Prediction Sets."
   *Journal of the ACM* **68(6), 1–34 (2021)**. DOI: 10.1145/3478535
   (CrossRef-verified; v1's "71(2), 2024" was wrong.)
   → The certification frame: ship only when risk is bounded at stated confidence.

3. **Angelopoulos, Bates, Candès, Jordan & Lei (2025)** — Learn then Test.
   "Learn then Test: Calibrating Predictive Algorithms to Achieve Risk Control."
   *Annals of Applied Statistics* **19(2), 1641–1662 (2025)**.
   DOI: 10.1214/24-AOAS1998 (CrossRef-verified; v1's "(2024)" was wrong.)
   → Fixed-sequence certification stopping at first failure.
   Note: Fisch & Schuster belong to Conformal Risk Control (arXiv:2208.02814), not LTT.

4. **Guo, Pleiss, Sun & Weinberger (2017)** — temperature scaling.
   "On Calibration of Modern Neural Networks." arXiv:1706.04599 (ICML 2017).
   → LocalHead calibration (LOO temperature scaling, T ≥ 1.0; PR #2).

5. **Brier (1950)** — Brier score. *Monthly Weather Review* 78(1), 1–3.
   → Calibration metrics exist in the calibration module and are exercised in
   tests; they are NOT yet attached to FitResult/certified policies (v1's
   "reported beside every certified policy" was false — corrected in README).

## B. Background — cited, NOT implemented by Reflex

- **Conformal prediction** — Angelopoulos & Bates (2023), "Conformal
  Prediction: A Gentle Introduction," *Found. Trends ML* 16, 494–591.
  DOI: 10.1561/2200000101. Foundation: Vovk, Gammerman & Shafer (2005).
  Reflex computes no nonconformity scores or prediction sets (grep-verified);
  it is selective classification with CP-bounded fixed-sequence certification.
  Conformal appears in the paper as background only.

## C. Positioning literature — Related Work

Verified on arXiv by Muse (Dec 20, 2026) unless noted:

- **FrugalGPT** — Chen, Zaharia & Zou (2023), arXiv:2305.05176 (TMLR 2024).
  Empirical cascade optimization, no finite-sample risk bounds. Positioning fair.
- **Selective classification** — Geifman & El-Yaniv (2017), arXiv:1705.08500.
  CORRECTION to v1: their SGR already gives a high-probability finite-sample
  selective-risk guarantee via a binomial bound. Reflex may NOT claim they lack
  bounds or refusal. Reflex's real delta: risk-bound gating applied to a
  multi-tier agent-action cascade runtime — policy-hash-bound policies, audit
  log, leakage-checked promotion, deterministic replay.
- **Conformal Cascade** — Dou, Lian & Li (2026), arXiv:2607.25018.
  DIRECT prior art: distribution-free guarantees for multi-tier LLM cascades.
  The paper must position against it head-on.
- **Compositional Conformal Risk Control** — Sun et al. (2026),
  arXiv:2611.11114. Concurrent prior art: stage-wise risk budgets for
  multi-stage LLM cascades, certified on held-out data.
- Also to cite (Grok-supplied, standard, spot-known): Conformal Risk Control
  (arXiv:2208.02814, ICLR 2024); Conformal Language Modeling
  (arXiv:2306.10193, ICLR 2024); Dekoninck et al., unified routing/cascading
  (arXiv:2410.10347, ICML 2025); RouteLLM (arXiv:2406.18665); AutoMix
  (arXiv:2310.12963); Hybrid LLM (arXiv:2404.14618); Chow (1970);
  El-Yaniv & Wiener (2010); SelectiveNet (arXiv:1901.09192).
- Used in code but not yet cited (Grok finding, plausible, verify at draft):
  risk-coverage curves (fit.py), ECE binning (Naeini et al. 2015), PSI drift
  (drift.py), Laplace-smoothed Naive Bayes log-odds (head.py).

## D. In-repo evidence (results section rests on these, nothing else)

- `VERIFICATION.md` — P1–P7: CP soundness (Hypothesis 500), breach sims
  (new rule 3.0% vs old 46.5% attainable protocol), frozen-suite agreement 1.0000.
- `EVALS.md` — 44-scenario suite, agreement 1.0000 (44/44). EVALS itself warns
  the 15/15 job-watcher suite is a regression gate, not generalization evidence.
- `PR-INDEX.md` — PR10 (certification, min_support floors 59/29/90 — Grok
  verified the math exact), PR12 (frozen 18-posting suite, 15 labeled).
- README "References — and what is original here" (corrected Dec 20, 2026, ea324fd).
- Agent Action Gate demo (Dec 19, 2026): 44 real agent actions, certification
  REFUSED (CP bound 0.1441), 5 BLOCK / 39 ASK / 0 ALLOW — goal-workspace record,
  not yet in the repo.

## E. Limits the paper must state (added per Grok critique)

1. No hosted LLM backend evaluated yet — T2/T3 tiers are scripted stand-ins.
2. No real-world labeled dataset certified yet — certification evidence is
   synthetic (n=1500) plus the frozen job-watcher regression suite.
3. Guarantees assume i.i.d. data; the PSI drift check in drift.py is heuristic.
4. ~~`promotion_gate()` plug-in risk~~ — FIXED Dec 20, 2026 (PR #4, merged
   31e6413): the gate now decides on the one-sided CP upper bound, checks a
   caller-supplied calibration split for intersection with the certification
   set, and FitResult carries calibration metrics. Suite on merged main:
   202 passed, 6 skipped (verified by Muse post-merge).
5. Certification is per-policy on frozen suites — a regression/acceptance
   gate, never a selective-risk guarantee about future data.

## F. Framing (per Grok hostile-reviewer pass, accepted)

- Frame as a **systems + verification contribution**, not statistical novelty.
  Do not claim originality for CP bounds, fixed-sequence LTT, refusal on
  failed bounds, or the 59/29/90 floors.
- The contribution: an auditable, policy-hash-bound cascade runtime with
  leakage-checked promotion and deterministic replay, positioned directly
  against Conformal Cascade (2607.25018) and CompCRC (2611.11114).
- Strongest future experiment: one real LLM tier + one real labeled dataset
  (n ≥ 200) showing refusal below the floor and valid certification above it.
