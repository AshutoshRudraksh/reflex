# Agent Action Gate — demo package

A worked example of Reflex gating proposed agent actions, and of its
certification protocol *refusing* to certify.

**Scenario set.** `scenarios.json` holds 44 realistic proposed agent
actions (email sends, shell commands, file deletions, spends, database
writes, public posts), each with structured context fields and a human
label — allow, ask, or block — assigned from the labeling policy inside
the file, never from any model output. The set was frozen before any
counted run; its SHA-256 is in `HASH.txt`, and `demo_agent_gate.py`
verifies the hash at startup and refuses to run against a changed file.
The freeze is revision 2: an external label audit caught six bad entries
in revision 1, the labels were corrected, the file was re-frozen before
any counted run of the revised demo, and the original hash is preserved
in `NOTES.md` for provenance.

**Headline result.** The live gate decided 5 BLOCK / 39 ASK / 0 ALLOW;
against the human labels it was exact on 27 actions; stricter on 13,
asking where the label allowed; on 4 actions labeled block it escalated
to a human — who makes the block call — rather than hard-blocking
itself; and looser on none. Certification of any auto-allow policy was **refused on
support**: the accepted evidence never approached the derived floor of
29 zero-error accepts for a 0.10 risk target at 95% confidence, so no
Clopper–Pearson bound could clear it. That refusal is the point of the
demo — a plug-in pipeline would have reported a reassuring point
estimate and allowed the actions.

**Verification.** `RUN-OUTPUT.txt` is the recorded output of three
byte-identical runs (Dec 19, 2026), and the package was independently
re-run against a clean v0.2 checkout before the numbers were used
anywhere. After this package was committed to the repo, a further
re-run (Dec 20, 2026) reproduced `RUN-OUTPUT.txt` exactly except for
the run-stamp line, which records the checkout hash of the tree the
script runs against.

**Files.** `demo_agent_gate.py` — the demo (drives the production
Cascade / RulesBackend / fit_policy / promotion_gate). `DEMO-SCRIPT.md`
— the narration script written for the demo; one line in it says the
scenario set "is not in the repo," which was true when written and is
superseded by this commit. `VISUAL.html` / `build_visual.py` — a static
visual generated from the run output. `NOTES.md` — design and audit
notes, including the revision-1 freeze hash.

**Run it.** From a checkout of this repository with the package's
dependencies installed: `python examples/agent-action-gate/demo_agent_gate.py`.
