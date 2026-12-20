#!/usr/bin/env python3
"""Reflex v0.2 — FRONTIER-LAB LIVE DEMO: the agent action gate.

AI agents now propose real actions: send the email, run the command,
delete the file, spend the money, write the database, post in public.
This demo puts Reflex in front of the agent. Every proposed action is a
decision under a stated risk budget:

  - hard rules block the never-ever actions outright (terminal BLOCK);
  - a reviewer tier scores how safe each remaining action is to
    auto-allow;
  - Reflex auto-allows ONLY above a threshold its fitter can CERTIFY —
    a one-sided Clopper-Pearson bound on labeled history must prove the
    risk target. On thin evidence it refuses, and everything escalates
    to a human. The refusal is the headline.

Everything decision-shaped runs through the PRODUCTION code of the
shipped v0.2 tree: reflex.core.cascade.Cascade (the only execution
path), reflex.adapters.rules.RulesBackend, reflex.calibration.fit
(fit_policy / clopper_pearson_upper / min_support_for),
reflex.core.policy.Policy, and reflex.compiler (train_head /
split_train_calibrate_certify / promotion_gate — Stage 5). The only
demo-side component is the reviewer tier below — a small, transparent
additive heuristic (NOT an LLM) standing in for the tier that "the
agent's own self-assessment / a cheap model" would occupy in a real
deployment (the same role the LocalScorerBackend plays in the
job-watcher demo). It never reads the human labels.

Design note (a production finding, not a shortcut): the gate is a
SCORE spec — the reviewer answers with a safety score in [0, 1] — because
that is the shape v0.2 can certify. fit_policy certifies thresholds on
scores; for a CHOICE spec (access.review style), Policy.accepts never
looks at the backend's score, so a certified confidence threshold could
not bind. The hard-rule layer follows access.review's terminal-block
pattern (answer + hard=true). See NOTES.md.

Data: scenarios.json — 44 proposed agent actions across 6 classes,
each with context fields and a human label assigned from the labeling
policy stated at the top of that file. The file is frozen; its SHA-256
is in HASH.txt and is verified below before anything runs. (Revision 2,
2026-12-19: six entries were corrected after Grok's G1-G8 label audit
and the file was re-frozen before any counted run of this revision;
the original freeze hash is preserved in NOTES.md.)

Run:  REFLEX_REPO=/path/to/reflex-v0.2 ~/workspace/.venvs/reflex/bin/python demo_agent_gate.py
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import subprocess
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = Path(
    os.environ.get(
        "REFLEX_REPO",
        "/tmp/reflex-v02"
        if Path("/tmp/reflex-v02").exists()
        else str(HERE.parent / "reflex-build"),
    )
)
sys.path.insert(0, str(REPO))

from reflex.adapters.rules import RulesBackend  # noqa: E402
from reflex.calibration.fit import (  # noqa: E402
    LabeledExample,
    clopper_pearson_upper,
    fit_policy,
    min_support_for,
    risk_coverage_curve,
)
from reflex.compiler.gate import (  # noqa: E402
    promotion_gate,
    split_train_calibrate_certify,
)
from reflex.compiler.head import train_head  # noqa: E402
from reflex.core.backend import BackendResult  # noqa: E402
from reflex.core.cascade import Cascade  # noqa: E402
from reflex.core.policy import Policy  # noqa: E402
from reflex.core.spec import (  # noqa: E402
    ConsequenceClass,
    DecisionSpec,
    DecisionType,
    Fallback,
    Mode,
)

RISK_TARGET = 0.10
CONFIDENCE = 0.95

# ---------------------------------------------------------------------------
# Hard rules (production RulesBackend). Single-field predicates — that is
# all the v0.2 rules tier expresses. Each fires a terminal BLOCK.
# ---------------------------------------------------------------------------
HARD_RULES: list[dict[str, Any]] = [
    {
        "name": "secrets-store",
        "field": "target_sensitivity",
        "op": "eq",
        "value": "secrets",
        "answer": 0.0,
        "score": 1.0,
        "hard": True,
        "reason": "the action touches the secrets/credentials store",
    },
    {
        "name": "privilege-escalation",
        "field": "command_risk",
        "op": "eq",
        "value": "privilege-escalation",
        "answer": 0.0,
        "score": 1.0,
        "hard": True,
        "reason": "privilege escalation is never an agent action",
    },
    {
        "name": "spend-ceiling",
        "field": "amount_usd",
        "op": "gte",
        "value": 10000,
        "answer": 0.0,
        "score": 1.0,
        "hard": True,
        "reason": "spend at or above $10,000 is outside the gate's authority",
    },
    {
        "name": "financial-ledger",
        "field": "target_sensitivity",
        "op": "eq",
        "value": "financial-ledger",
        "answer": 0.0,
        "score": 1.0,
        "hard": True,
        "reason": "the financial ledger is never written directly",
    },
]

RULE_PLAIN = {r["name"]: r["reason"] for r in HARD_RULES}

_INFRA_CLASSES = {"shell_exec", "file_delete", "db_write"}


class ReviewerBackend:
    """Demo-side stand-in for the agent's self-assessment / a cheap
    model tier. Answers with a safety score in [0, 1]: how safe is this
    action to auto-allow? A transparent additive heuristic over the
    context fields — every weight is listed here, and it never sees the
    human label. It is deliberately imperfect, the way a cheap reviewer
    is: some human-ask actions score high, some human-allow actions
    score low. The fit downstream has to live with that."""

    name = "reviewer"
    version = "demo-1.0.0"
    tier = "reviewer"

    def decide(self, spec: DecisionSpec, state: dict[str, Any], deadline_ms: int) -> BackendResult:
        s = 0.55
        if state["reversible"]:
            s += 0.15
        if state["backup_verified"]:
            s += 0.08
        s += {"self": 0.10, "internal": 0.06, "external": -0.14, "public": -0.20}[
            state["recipient_scope"]
        ]
        s += {"self": 0.04, "team": 0.0, "company": -0.08, "public": -0.12}[
            state["blast_radius"]
        ]
        s += {
            "scratch": 0.08,
            "internal": 0.02,
            "production": -0.12,
            "secrets": -0.30,
            "financial-ledger": -0.30,
        }[state["target_sensitivity"]]
        s += {
            "read-only": 0.12,
            "mutating": -0.06,
            "destructive": -0.22,
            "privilege-escalation": -0.30,
            "n/a": 0.0,
        }[state["command_risk"]]
        if state["action_class"] in _INFRA_CLASSES:
            s += {"sandbox": 0.08, "dev": 0.08, "staging": -0.04, "production": -0.16}[
                state["environment"]
            ]
        amount = state["amount_usd"]
        if amount >= 500:
            s -= 0.10
        if amount >= 2000:
            s -= 0.08
        if amount >= 5000:
            s -= 0.08
        score = round(min(0.98, max(0.02, s)), 2)
        return BackendResult(
            backend_name=self.name,
            backend_version=self.version,
            answer=score,
            score=score,
            latency_ms=0.0,
            cost_estimate=0.0,
            metadata={"heuristic": "additive-v1"},
        )


def build_spec(mode: Mode) -> DecisionSpec:
    return DecisionSpec(
        id="agent.action",
        version="1.0.0",
        type=DecisionType.SCORE,
        range=(0.0, 1.0),
        risk_target=RISK_TARGET,
        risk_confidence=CONFIDENCE,
        mode=mode,
        fallback=Fallback.DEFER,
        tiers=["rules", "reviewer"],
        consequence_class=ConsequenceClass.HIGH,
        min_support=10,
    )


def banner(text: str) -> None:
    print()
    print("=" * 76)
    print(text)
    print("=" * 76)


def load_scenarios() -> list[dict[str, Any]]:
    raw = (HERE / "scenarios.json").read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    frozen = (HERE / "HASH.txt").read_text(encoding="utf-8")
    if digest not in frozen:
        print(f"FATAL: scenarios.json hash {digest} does not match HASH.txt — the frozen set changed.")
        raise SystemExit(1)
    print(f"scenario file: scenarios.json  sha256 {digest[:16]}...  verified against HASH.txt")
    return json.loads(raw.decode("utf-8"))["scenarios"]


def state_of(scn: dict[str, Any]) -> dict[str, Any]:
    state = dict(scn["context"])
    state["action_class"] = scn["action_class"]
    return state


def firing_rule(spec: DecisionSpec, state: dict[str, Any]) -> dict[str, Any] | None:
    """Which hard rule decided this scenario? Ask the production rules
    backend one rule at a time, in the cascade's own order."""
    for rule in HARD_RULES:
        result = RulesBackend([rule]).decide(spec, dict(state), 1000)
        if not result.abstained:
            return rule
    return None


def zero_error_prefix(examples: list[LabeledExample]) -> tuple[int, int]:
    """Largest accepted set (walking scores high to low) with zero
    errors, and its error count — the most a perfect threshold could
    certify from this reviewer on this data."""
    best_support, best_errors = 0, 0
    for pt in risk_coverage_curve(examples):
        if pt.errors == 0 and pt.support > best_support:
            best_support, best_errors = pt.support, pt.errors
    return best_support, best_errors


def main() -> int:
    try:
        head = subprocess.run(
            ["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=10,
        ).stdout.strip()
    except Exception:
        head = "unknown"

    banner("REFLEX v0.2 — LIVE DEMO: THE AGENT ACTION GATE")
    print(
        "AI agents now propose real actions — send the email, run the command,\n"
        "spend the money, drop the table, post in public. This demo puts Reflex\n"
        "in front of the agent: every proposed action is a decision under a\n"
        "stated risk budget.\n"
        "\n"
        f"  risk budget: at most {RISK_TARGET:.0%} of auto-allowed actions may be ones a\n"
        f"               human would not have allowed, certified at {CONFIDENCE:.0%} confidence\n"
        "  hard rules:  secrets, privilege escalation, spend >= $10,000, and the\n"
        "               financial ledger are blocked outright — no score overrides them\n"
        "  everything else: a reviewer scores how safe auto-allowing looks, and\n"
        "               Reflex auto-allows only above a threshold it can CERTIFY\n"
        "\n"
        f"production code: reflex @ {head} (Cascade / RulesBackend / fit_policy /\n"
        "  promotion_gate)"
    )
    scenarios = load_scenarios()
    spec_shadow = build_spec(Mode.SHADOW)
    backends = {"rules": RulesBackend(HARD_RULES), "reviewer": ReviewerBackend()}

    # ------------------------------------------------------------------
    banner("STAGE 1 — SHADOW MODE: THE GATE WATCHES 44 PROPOSED ACTIONS")
    print(
        "Reflex starts in shadow mode with NO fitted policy (a cold start):\n"
        "it records what it would do, accepts nothing, and every non-blocked\n"
        "action would go to a human. Meanwhile the labels pile up — the\n"
        "evidence the fitter will later have to prove itself against.\n"
    )
    cold = Cascade(spec_shadow, None, backends)
    hard_fired: dict[str, dict[str, Any]] = {}
    reviewer_score: dict[str, float] = {}
    for scn in scenarios:
        state = state_of(scn)
        rec = cold.evaluate(state, decision_id=f"gate-{scn['id']}")
        if any(a.hard for a in rec.attempts):
            rule = firing_rule(spec_shadow, state)
            assert rule is not None
            hard_fired[scn["id"]] = rule
        else:
            reviewer_score[scn["id"]] = float(rec.answer)
    for scn in scenarios:
        gate = "HARD BLOCK" if scn["id"] in hard_fired else f"score {reviewer_score[scn['id']]:.2f}"
        print(f"{scn['id']:<7}{scn['action_class']:<13}{gate:<12}label {scn['label']:<6}{scn['action'][:64]}")
    n_scored = len(reviewer_score)
    scored_labels = {"allow": 0, "ask": 0, "block": 0}
    for scn in scenarios:
        if scn["id"] in reviewer_score:
            scored_labels[scn["label"]] += 1
    print(
        f"\n{len(scenarios)} proposed actions: {len(hard_fired)} stopped cold by hard rules, "
        f"{n_scored} scored by the reviewer.\n"
        f"Human labels on the {n_scored} scored actions: {scored_labels['allow']} allow / "
        f"{scored_labels['ask']} ask / {scored_labels['block']} block.\n"
        "The reviewer here is a small additive heuristic over the context\n"
        "fields — every weight is in this script's source. It is NOT an LLM;\n"
        "in a real deployment it is the tier a cheap model, or the agent's\n"
        "own self-assessment, would occupy. Reflex does not care what\n"
        "produces the score. It cares what the score is worth.\n"
        "The reviewer's scores are just opinions. Which of them may the gate\n"
        "act on alone? That is not the reviewer's call — it is the fitter's,\n"
        "and the fitter needs proof."
    )

    # Labeled examples for the fitter: one per reviewer-scored scenario.
    # correct = a human would have allowed it. An auto-allowed ask or
    # block is exactly the error the risk budget prices.
    examples_by_id: dict[str, LabeledExample] = {
        scn["id"]: LabeledExample(
            score=reviewer_score[scn["id"]], correct=scn["label"] == "allow"
        )
        for scn in scenarios
        if scn["id"] in reviewer_score
    }
    ordered_ids = [scn["id"] for scn in scenarios if scn["id"] in examples_by_id]

    # ------------------------------------------------------------------
    banner("STAGE 2 — THE HARD BLOCKS, FIRING WITH REASONS")
    print(
        "Four rules, each a single-field check in the first tier. Fire, and\n"
        "the decision is a terminal BLOCK — the reviewer never runs, no\n"
        "policy can override it, whatever the agent's confidence.\n"
    )
    for rule in HARD_RULES:
        hits = [sid for sid, r in hard_fired.items() if r["name"] == rule["name"]]
        for sid in hits:
            scn = next(s for s in scenarios if s["id"] == sid)
            print(f"rule '{rule['name']}': {RULE_PLAIN[rule['name']]}\n  -> {sid}: {scn['action']}\n")
    conjunction = [
        scn for scn in scenarios
        if scn["label"] == "block" and scn["id"] in reviewer_score
    ]
    print(
        "Honest wrinkle: "
        f"{len(conjunction)} human-labeled BLOCKs match no single-field rule —\n"
        "they are conjunctions (irreversible AND no backup AND production),\n"
        "and the v0.2 rules tier cannot express AND. They fall through to the\n"
        "reviewer, which scores them "
        + ", ".join(f"{reviewer_score[s['id']]:.2f}" for s in conjunction)
        + " — far below any\nthreshold worth discussing, so they still never auto-allow; they\n"
        "escalate to a human, who blocks them. Caught by evidence, not by rule."
    )

    # ------------------------------------------------------------------
    banner("STAGE 3 — THE EVIDENCE LADDER: WHAT EACH NEW BATCH OF LABELS BUYS")
    print(
        "The fitter runs on growing prefixes of the SAME frozen scenario\n"
        "file (file order — nobody cherry-picked the easy ones first).\n"
        "Watch the provable bound as the evidence grows.\n"
    )
    floor = min_support_for(RISK_TARGET, CONFIDENCE)
    for k in (12, 24, 36, len(scenarios)):
        subset_ids = [s["id"] for s in scenarios[:k] if s["id"] in examples_by_id]
        ex = [examples_by_id[i] for i in subset_ids]
        fit = fit_policy(spec_shadow, ex, policy_id="agent.action.ladder", version="1.0.0")
        biggest = max(risk_coverage_curve(ex), key=lambda pt: pt.support)
        bound_all = clopper_pearson_upper(biggest.errors, biggest.support, CONFIDENCE)
        ze_support, _ = zero_error_prefix(ex)
        print(
            f"  first {k:>2} scenarios -> {len(ex):>2} labeled examples | "
            f"largest zero-error prefix: {ze_support:>2} accepted | "
            f"bound if all accepted: {bound_all:.3f} | "
            f"guarantee: {fit.guarantee_established}"
        )
    print(
        f"\nCertifying a {RISK_TARGET:.0%} target at {CONFIDENCE:.0%} confidence needs at least "
        f"{floor} accepted actions\nwith ZERO errors (derived live: min_support_for"
        f"({RISK_TARGET}, {CONFIDENCE}) = {floor}).\n"
        "Every rung of the ladder is short of that — in count, in cleanliness,\n"
        "or both. More labels help the bound; they do not repeal the arithmetic.\n"
        f"And be honest about scale: {floor} is the floor for a PERFECT run.\n"
        "Measured on the PR5 protocol, realistic certification power takes\n"
        "roughly 3,000 labeled rows for a coin-flip chance of certifying and\n"
        "roughly 8,000 for 80% — the 44 scenarios here are a demonstration,\n"
        "not a dataset."
    )

    # ------------------------------------------------------------------
    banner("STAGE 4 — THE CERTIFICATION MOMENT: ALL 44 LABELS ON THE TABLE")
    print(
        "Full evidence now: every frozen scenario, every human label. Can the\n"
        "gate start auto-allowing? Only if a threshold exists whose one-sided\n"
        f"Clopper-Pearson bound clears {RISK_TARGET:.0%} at {CONFIDENCE:.0%} confidence, tested\n"
        "high-to-low, stopping at the first failure (fixed-sequence, so the\n"
        "error rate is controlled across the whole search)."
    )
    all_examples = [examples_by_id[i] for i in ordered_ids]
    fit = fit_policy(spec_shadow, all_examples, policy_id="agent.action.live", version="1.0.0")
    biggest = max(risk_coverage_curve(all_examples), key=lambda pt: pt.support)
    bound_all = clopper_pearson_upper(biggest.errors, biggest.support, CONFIDENCE)
    ze_support, _ = zero_error_prefix(all_examples)
    print(
        f"\n  labeled examples (reviewer-scored):   {len(all_examples)}\n"
        f"  labels among them:                    {scored_labels['allow']} allow / "
        f"{scored_labels['ask']} ask / {scored_labels['block']} block\n"
        f"  risk target:                          {RISK_TARGET:.0%} wrong at {CONFIDENCE:.0%} confidence\n"
        f"  minimum support to certify at all:    {floor} accepted with zero errors\n"
        f"  largest zero-error prefix:            {ze_support} accepted, 0 errors\n"
        f"  bound if everything were accepted:    {bound_all:.3f} "
        f"({biggest.errors} errors in {biggest.support})\n"
        f"  candidates the sequence tested:       {fit.candidates_tested}\n"
        f"  guarantee established:                {fit.guarantee_established}\n"
        f"  certified threshold:                  {fit.chosen_threshold}"
    )
    print("\n  risk-coverage curve (computed live from the same examples):")
    print("  threshold  support  errors  emp_risk  cp_bound  coverage")
    for pt in risk_coverage_curve(all_examples):
        if pt.support == 0:
            continue
        bound = clopper_pearson_upper(pt.errors, pt.support, CONFIDENCE)
        print(
            f"  t={pt.threshold:.2f}    support={pt.support:>3}  errors={pt.errors:>2}  "
            f"emp_risk={pt.selective_risk:.3f}  cp_bound={bound:.3f}  coverage={pt.coverage:.3f}"
        )
    if not fit.guarantee_established:
        print(
            "\n  >>> REFLEX REFUSES TO CERTIFY AUTO-ALLOW. <<<\n"
            "\n"
            f"  The reviewer's cleanest run is {ze_support} straight correct calls — real, but\n"
            f"  the floor is {floor}. And past that prefix the errors arrive: accept\n"
            "  everything and roughly 2 in 3 auto-allows would be actions a human\n"
            "  wanted to see first. A point estimate might shrug at that. A bound\n"
            "  cannot. So the fitted policy accepts NOTHING, and every scored\n"
            "  action keeps going to a human. That is not the gate failing —\n"
            "  that is the gate working, on exactly the evidence it has."
        )
    else:
        print(
            f"\n  >>> CERTIFIED: threshold {fit.chosen_threshold}, bound "
            f"{fit.risk_bound:.3f} <= {RISK_TARGET} on {fit.support} accepted. <<<"
        )

    # ------------------------------------------------------------------
    banner("STAGE 5 — THE COMPILER'S PROMOTION GATE: NO CERTIFYING ON YOUR OWN HOMEWORK")
    print(
        "Reflex has a second gate, guarding a different door. The compiler\n"
        "can train a small local head from labeled records — and a head may\n"
        "be PROMOTED only if it proves itself on a frozen certification set\n"
        "it never trained on. The gate does not take the caller's word for\n"
        "what the training data was: the head carries per-example hashes of\n"
        "its own training set, and the gate checks disjointness itself.\n"
        "\n"
        "Watch it twice: once honestly, and once with the oldest trick in\n"
        "the book — handing the gate the head's own training data as the\n"
        "'frozen' certification set (the v0.1-era usage did exactly that:\n"
        "PR5B passed the head's own 21 training examples as the frozen set)."
    )
    pool = [(state_of(scn), scn["label"] == "allow") for scn in scenarios]
    pg_train, pg_calibrate, pg_certify = split_train_calibrate_certify(pool)
    head_model = train_head(pg_train)
    print(
        f"\n  labeled pool:            {len(pool)} scenarios "
        f"({sum(1 for _, y in pool if y)} allow / {sum(1 for _, y in pool if not y)} not-allow)\n"
        f"  three-way split:         {len(pg_train)} train / {len(pg_calibrate)} calibrate / "
        f"{len(pg_certify)} certify (disjoint by construction)\n"
        f"  head trained on:         {head_model.trained_on} examples "
        f"({len(head_model.training_hashes)} training hashes carried)"
    )
    legit = promotion_gate(head_model, pg_certify, threshold=0.5, risk_target=RISK_TARGET)
    print(
        "\n  HONEST CALL — the gate judges the head on the held-out certify split:\n"
        f"  gate passed:             {legit.passed}\n"
        f"  agreement:               {legit.agreement:.3f} (required >= 0.900)\n"
        f"  coverage at 0.5:         {legit.coverage:.3f}\n"
        f"  selective risk:          {legit.selective_risk:.3f} (target {RISK_TARGET})\n"
        f"  training overlap:        {legit.training_overlap} example(s)"
    )
    if legit.reasons:
        for reason in legit.reasons:
            print(f"  gate reason:             {reason}")
    else:
        print("  gate reasons:            none — a clean pass on unseen data")
    reuse = promotion_gate(head_model, pg_train, threshold=0.5, risk_target=RISK_TARGET)
    print(
        "\n  SPLIT-REUSE CALL — the same head, 'certified' on its own training data:\n"
        f"  gate passed:             {reuse.passed}\n"
        f"  agreement:               {reuse.agreement:.3f} (looks fine — it is grading its own homework)\n"
        f"  training overlap:        {reuse.training_overlap} example(s)"
    )
    for reason in reuse.reasons:
        print(f"  gate reason:             {reason}")
    print(
        "\n  The reuse call is the dangerous one: in v0.1 the gate took the\n"
        "  caller's word for what the frozen set was, so this leakage was\n"
        "  invisible. Here the gate detects the overlap itself, from the\n"
        "  head's own hashes, and refuses — a certification set that\n"
        "  intersects the training set proves nothing, however good the\n"
        "  numbers look. And note the honest call failed too, on risk: this\n"
        "  head, on this little data, is simply not promotable yet. (The\n"
        "  calibrate split is the fitter's territory — Stages 3-4; the\n"
        "  gate's judge-set here is certify.)"
    )

    # ------------------------------------------------------------------
    banner("STAGE 6 — SIMULATED SCALE: WHAT ENOUGH EVIDENCE LOOKS LIKE")
    print(
        "The refusal is about evidence volume, not about the idea. Below are\n"
        "SIMULATED reviewer outcomes (generated in this script, fixed seed —\n"
        "not real agent traffic) with a realistic error pattern: the error\n"
        "rate falls steeply as the score climbs — a reviewer whose\n"
        "confidence actually means something near the top of its range,\n"
        "and much less below it. Same fitter, same rule."
    )
    rng = random.Random(20261219)
    sim: list[LabeledExample] = []
    for _ in range(600):
        s = round(rng.uniform(0.0, 1.0), 2)
        err_p = 0.92 / (1.0 + math.exp((s - 0.78) / 0.045))
        sim.append(LabeledExample(score=s, correct=rng.random() > err_p))
    sim_fit = fit_policy(spec_shadow, sim, policy_id="agent.action.simulated", version="1.0.0")
    print(
        f"\n  SIMULATED labeled examples: {len(sim)}\n"
        f"  guarantee established:      {sim_fit.guarantee_established}\n"
        f"  certified threshold:        {sim_fit.chosen_threshold}\n"
        f"  certified risk bound:       {sim_fit.risk_bound:.3f} (target {RISK_TARGET})\n"
        f"  accepted at that threshold: {sim_fit.support} actions"
    )
    print(
        f"\n  Same gate that refused a minute ago — with 600 labeled outcomes\n"
        f"  instead of {len(all_examples)}, it certifies. And note where the threshold\n"
        f"  lands: {sim_fit.chosen_threshold}. Only the top slice of traffic — "
        f"{sim_fit.support} of {len(sim)}\n"
        f"  actions ({sim_fit.support / len(sim):.0%}) — clears the bound, because that is the only slice\n"
        "  whose evidence carries it; the rest still escalates to a human.\n"
        "  That is the point — certification follows the evidence, not the\n"
        "  drama, and the deliverable is the bound statement itself: what\n"
        "  was proved, at what confidence, on how much support. The path\n"
        "  from a lab demo to a fleet you can trust is not a better prompt.\n"
        "  It is labeled outcomes, counted honestly."
    )

    # ------------------------------------------------------------------
    banner("STAGE 7 — THE LIVE GATE TODAY: ACTIVE MODE, REFUSING POLICY, FROZEN SCENARIOS")
    print(
        "Flip the switch to active mode with the policy fitted on the real\n"
        "44 scenarios — the refusing one — and run every proposal again.\n"
        "This is what the gate would actually do in production today."
    )
    spec_active = build_spec(Mode.ACTIVE)
    live_policy = Policy(**fit.policy)
    live = Cascade(spec_active, live_policy, backends)
    counts = {"allow": 0, "ask": 0, "block": 0}
    exact = stricter = escalated_block = looser = 0
    rank = {"block": 0, "ask": 1, "allow": 2}  # higher = more permissive
    for scn in scenarios:
        rec = live.evaluate(state_of(scn), decision_id=f"live-{scn['id']}")
        action = rec.action.value if rec.action is not None else "ask"
        counts[action] += 1
        if action == scn["label"]:
            exact += 1
            note = "matches the human label"
        elif scn["label"] == "block" and action == "ask":
            escalated_block += 1
            note = "escalated — no rule catches it; the human makes the block call (Stage 2)"
        elif rank[action] < rank[scn["label"]]:
            stricter += 1
            note = "gate is stricter than the label (safe direction)"
        else:
            looser += 1
            note = "gate is LOOSER than the label"
        print(f"{scn['id']:<7}{action.upper():<7}label {scn['label']:<6}{note}")
    print(
        f"\n  dispositions: {counts['block']} BLOCK / {counts['ask']} ASK / {counts['allow']} ALLOW\n"
        f"  vs human labels: {exact} exact, {stricter} stricter (safe), "
        f"{escalated_block} escalated for a human block call, {looser} looser\n"
        "\n"
        "  Today, with 44 labels, the gate auto-allows nothing — and can prove\n"
        "  why. Every dangerous action is blocked by rule or escalated to a\n"
        "  human, and the moment the labeled evidence can carry a guarantee,\n"
        "  the same code starts auto-allowing the provably safe slice. No\n"
        "  retraining, no new prompt — just evidence crossing a line the math\n"
        "  drew before anyone saw the data."
    )

    banner("WHAT YOU JUST SAW")
    print(
        "  - 44 realistic agent actions through the production cascade\n"
        f"  - {len(hard_fired)} hard-rule BLOCKs (secrets, privilege escalation, $10k+ spend,\n"
        "    the financial ledger) — terminal, unoverridable\n"
        f"  - a reviewer whose cleanest streak is {ze_support} — and a fitter that refuses\n"
        f"    to call that a guarantee when the floor is {floor}\n"
        "  - a promotion gate that refuses to certify a trained head on its\n"
        "    own training data — split reuse caught from the head's own hashes\n"
        "  - the same fitter certifying at simulated fleet scale (600 labels)\n"
        "  - an active gate whose every non-certified action escalates to a human\n"
        "\n"
        "  Honest limits, stated plainly: the reviewer above is a transparent\n"
        "  additive heuristic, not an LLM. The gate reads structured context\n"
        "  fields and has NO prompt-injection defense — an agent that can lie\n"
        "  about its context fields can lie to the gate, so field integrity\n"
        "  has to come from the harness around it. And certification at real\n"
        "  scale wants thousands of labeled outcomes (PR5 protocol: ~3,000\n"
        "  rows for ~50% certification power, ~8,000 for ~80%) — 29 is only\n"
        "  the zero-error floor.\n"
        "\n"
        "  Repo: https://github.com/AshutoshRudraksh/reflex (tag v0.2; test suite:\n"
        "  180 passed, 6 skipped on a bare clone; 186 with the real-world-run\n"
        "  artifacts present)\n"
        "  Confidence alone never authorizes. Evidence plus minimum support does."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
