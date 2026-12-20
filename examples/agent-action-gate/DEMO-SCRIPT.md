# Reflex v0.2 — Live Demo Script: The Agent Action Gate

**Runtime:** 4–6 minutes. **Audience:** frontier AI labs and startups running agents that act.
**You need:** a terminal running `demo_agent_gate.py` (output also in `RUN-OUTPUT.txt`) and `VISUAL.html` open in a browser for the close.
**Delivery note:** pause on the Stage 4 refusal. That silence is the demo.

---

### 0:00 — The hook

"Your agent can write code. Increasingly, it can also *do* things — send the email, run the command, spend the money, drop the table, post in public. Every one of those is a decision somebody used to make.

So here's the question nobody's stack answers well: **who gates the agent — and what proof does the gate need before it lets an action run alone?**

This is Reflex. It's a decision runtime. It sits in front of the agent, and every proposed action goes through it. Let me show you on 44 realistic proposed actions — emails, shell commands, file deletions, purchases, database writes, public posts — each one labeled by a human: allow it, ask first, or block it. The labels were frozen and hashed before anything ran. Nobody tuned them after seeing results."

### 0:45 — Stage 1: shadow mode

*[Run the script. Stage 1 table scrolls.]*

"Reflex starts the way you'd want any gate to start: in shadow mode — it watches, records everything, acts on nothing. Five actions never get past the first tier. The rest get a score from a reviewer. Full disclosure about that reviewer: in this demo it's a small additive heuristic — every weight is printed in the script. It is *not* an LLM. In your stack that tier might be a cheap model, or the agent grading itself. Reflex doesn't care what produces the score. It cares what the score is *worth*. A score is an opinion. Opinions are cheap. Watch what Reflex demands before it *acts* on one."

### 1:15 — Stage 2: the hard blocks

"Tier one is dumb on purpose: four hard rules. Touch the secrets store — blocked. Escalate privileges — blocked. Spend ten thousand or more — blocked, that's procurement's job. Write the payments ledger directly — blocked. Terminal means terminal: no confidence score talks its way past these.

One honest wrinkle, and I'll show it rather than hide it: four actions a human labeled 'block' match *no* single rule — they're blocks because of a combination: irreversible, *and* no backup, *and* production. The rules in this version check one field at a time, so combinations fall through to the reviewer — which scores them 0.21, 0.25, 0.25, 0.11. They still never run alone. They escalate, and the human blocks them. Caught by evidence instead of by rule — I'd rather show you that seam than pretend it isn't there."

### 2:00 — Stage 3: the evidence ladder

"Now the part that makes this different from a prompt with a threshold in it. The fitter — the component that decides what may be auto-allowed — works from labeled outcomes, and it doesn't certify vibes. It certifies a *bound*.

Translation: a Clopper–Pearson bound is the pessimistic end of a confidence interval — not 'we measured 4% errors,' but 'we can prove, at 95% confidence, the error rate is no worse than X.' Reflex auto-allows only when X clears the risk target — here, 10%.

And there's a floor, and the floor is arithmetic, not policy: to certify a 10% target at 95% confidence you need at least **29 accepted actions with zero errors**. Fewer than that, and certification is mathematically impossible no matter how clean the data looks.

Watch the ladder: 11 labels, 21, 31, 39 — and the reviewer's longest clean streak goes 3, 4, 6, 6. The bound improves as evidence grows. It never gets close. Every rung: no guarantee.

And that's the *optimistic* arithmetic — 29 is the floor for a perfect run. Measured on our own calibration protocol, realistic certification power takes roughly **3,000 labeled outcomes for a coin-flip chance of certifying, and roughly 8,000 for 80%**. Forty-four scenarios is a demonstration, not a dataset. Anyone who tells you their gate is 'certified' on a few dozen examples is selling you the point estimate in a costume."

### 2:45 — Stage 4: the refusal *(slow down here)*

*[Let the curve print. Then the refusal banner. Pause.]*

"Full evidence on the table. Thirty-nine scored actions: 13 a human would allow, 22 they'd want to see first, 4 they'd block outright. The reviewer's best run is six straight correct calls before its first mistake. The floor is twenty-nine. And past that clean prefix, the errors arrive: accept everything and 26 of 39 auto-allows would be actions a human wanted to see first — the provable bound is 0.79 against a 0.10 target.

So the fitter does the thing I built this whole system to do. **It refuses.** Guarantee established: false. Certified threshold: none. The policy it ships accepts *nothing*.

Every other agent framework I know would have taken the point estimate, seen a number that looked fine at some threshold, and started auto-allowing your agent's actions on a handful of clean examples. That's how an agent deletes the backups with a straight face. A guarantee that's wrong most of the time is worse than no guarantee — and 'no guarantee yet' is a complete, shippable answer."

### 3:30 — Stage 5: the promotion gate

*[Stage 5 prints.]*

"One more gate, guarding a different door — because 'who checks the checker' has a second answer in this system. The compiler can train a small local head from labeled records, and a head gets *promoted* only if it proves itself on a frozen certification set it never trained on.

Watch the honest call first: the pool splits three ways — 24 train, 9 calibrate, 11 certify. The head trains on the 24. On the held-out 11 it agrees with the human 91% of the time — and the gate *still* refuses it, because its selective risk on those few accepts is 0.25 against a 0.10 target. Not promotable yet. Correct answer.

Now the trick. We hand the gate the head's *own training data* as the 'certification set' — the oldest cheat in machine learning, and one the v0.1-era usage of this very gate actually committed. Agreement: 0.958, looks lovely. The gate refuses anyway — and it doesn't need anyone to confess. The head carries hashes of its own training examples; the gate checks the certification set against them and finds all 24 staring back. Its reason, verbatim: *'certification set intersects the training set on 24 examples; the gate never certifies on training data.'* A gate that can be fooled by relabeling your homework as an exam isn't a gate."

### 4:15 — Stage 6: it's the evidence, not the idea

*[Stage 6 prints.]*

"Same fitter, same rule — now with 600 labeled outcomes. These are simulated, and the demo says so on screen, because honesty about provenance is kind of the whole brand here. This simulated reviewer's error rate falls steeply as its score climbs — its confidence means something near the top of its range. With real volume, the gate certifies — and notice *where*: threshold 0.81, bound 0.080, 112 of 600 actions auto-allowed. Nineteen percent. Not a wide slice — the *earned* slice. The other 81% still escalates. The deliverable was never the threshold. It's the bound statement: what was proved, at what confidence, on how much support."

### 4:45 — Stage 7 + close

*[Stage 7 prints; switch to VISUAL.html.]*

"Flip to active mode with the real, refusing policy, and this is production today: 5 blocked, 39 escalated to a human, 0 auto-allowed. Twenty-seven dispositions match the human labels exactly, thirteen are stricter than the label — the safe direction — and four are escalations where the human makes the block call. Zero actions slipped past a label. The gate auto-allows nothing, and it can *prove why*, line by line — this page is generated from the run itself; every number on it was parsed out of the terminal output and cross-checked.

Three disclosures, because this audience will ask. One: the reviewer in this demo is a heuristic, not an LLM — bring your own judge, Reflex prices its opinion. Two: the gate reads structured context fields and has **no prompt-injection defense** — an agent that can falsify its own context fields can lie to the gate, so field integrity has to come from the harness around it; we don't pretend otherwise. Three: the sample sizes are real — the zero-error floor is 29, but plan on thousands of labeled outcomes before certification has actual power.

Here's the offer, and it's the opposite of most agent tooling: **don't trust your gate more as it gets more confident. Trust it exactly as much as its labeled evidence can prove.** Run Reflex in shadow mode on your own agent fleet. Label your own outcomes — your incidents, your near-misses, your boring Tuesdays. The day your evidence can carry a guarantee, the same code starts auto-allowing the provably safe slice. Not before.

Confidence alone never authorizes. Evidence plus minimum support does.

Repo's public — github.com/AshutoshRudraksh/reflex, tag v0.2. Test suite, stated precisely: **180 passed, 6 skipped on a bare clone; 186 with the real-world-run artifacts present**. The scenario set for this demo lives in the project folder next to the demo script — it is *not* in the repo. Its SHA-256 was frozen in that folder's HASH.txt before any counted run, and it was re-frozen once: an external audit caught six bad labels in the first freeze, we fixed the labels, re-froze, and kept the original hash in NOTES.md for provenance. Go break it."

---

**If asked "why not just use an LLM judge?":** "You can — as the reviewer tier. Reflex doesn't replace the judge; it decides how much the judge's opinion is *worth*, in units of labeled evidence. The judge proposes. The bound disposes."

**If asked "what's the risk target about?":** "It's a budget you state up front: at most this fraction of auto-allowed actions may be ones a human wouldn't have allowed, proven at a stated confidence. Different fleets pick different numbers. What you can't pick is whether the math checks your evidence — it does."

**If asked "can't the agent just lie about its context?":** "Yes — today, if it controls the fields, it can. The gate has no prompt-injection defense and we say so in the demo itself. The fields have to be attested by the harness that runs the agent, not narrated by the agent. That's a v0.3 problem and we'd rather name it than paper over it."
