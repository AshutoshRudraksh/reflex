"""Cross-PR integration: calibration -> Policy -> Cascade -> audit -> store,
and core Cascade vs the eval reference runner on the frozen suite.

These tests exist because PR2/PR3/PR5/PR7 were built in parallel against
contracts; this file proves the contracts actually compose.
"""

from pathlib import Path

from reflex.adapters.rules import RulesBackend
from reflex.calibration.fit import LabeledExample, fit_policy
from reflex.core.cascade import Cascade
from reflex.core.policy import Policy
from reflex.core.spec import Action
from reflex.eval.backends import ScriptedBackend
from reflex.eval.harness import load_suite
from reflex.observability import audit_records
from reflex.storage import Store

EVALS = Path(__file__).resolve().parent.parent / "evals"


def _suite():
    return load_suite(EVALS)


def _backends(suite, spec_id):
    backends = {}
    if suite.rules.get(spec_id):
        backends["rules"] = RulesBackend(suite.rules[spec_id])
    table = {k: tuple(v) for k, v in suite.scripted[spec_id].items()}
    backends["scripted"] = ScriptedBackend(table)
    return backends


def _policy_for(suite, spec_id):
    cfg = suite.accept[spec_id]
    return Policy(
        id=f"{spec_id}.eval", version="1.0.0", spec_id=spec_id,
        accept_min_score=cfg.get("accept_min_score"),
        accept_answers=cfg.get("accept_answers"),
        support=100, min_support_met=True, fit_set_hash="eval",
    )


def test_core_cascade_matches_reference_runner_on_frozen_suite():
    """For all three frozen specs, the production Cascade must produce
    the same action as the eval harness's expected outcome for every
    frozen scenario.

    v0.1 excluded access.review (14 scenarios): its action mapping
    existed only in the eval reference runner, not in production
    Policy semantics. v0.2 A2 unified the semantics in Cascade
    (PR11), so the exclusion is removed and all 44 scenarios are
    compared."""
    suite = _suite()
    checked = 0
    for spec_id in ("job.relevance", "spend.approval", "access.review"):
        spec = suite.specs[spec_id]
        cascade = Cascade(spec, _policy_for(suite, spec_id), _backends(suite, spec_id))
        for sc in suite.scenarios:
            if sc.spec_id != spec_id:
                continue
            rec = cascade.evaluate(sc.state)
            assert rec.action == sc.expected_action, (
                f"{sc.id}: cascade action {rec.action} != expected {sc.expected_action}"
            )
            checked += 1
    assert checked == 44  # 18 job.relevance + 12 spend.approval + 14 access.review


def test_calibration_dict_constructs_policy_and_drives_cascade():
    """PR5's fit_policy emits a dict; Policy(**dict) must accept it and the
    resulting policy must drive the production cascade."""
    suite = _suite()
    spec = suite.specs["job.relevance"]
    # Labeled examples derived from the frozen suite's scripted scores:
    # correct = the expected action was allow.
    examples = []
    for sc in suite.scenarios:
        if sc.spec_id != "job.relevance":
            continue
        entry = suite.scripted["job.relevance"].get(sc.state["case"])
        if not entry or entry[0] == "abstain":
            continue
        examples.append(LabeledExample(score=float(entry[1]),
                                       correct=sc.expected_action == Action.ALLOW))
    fit = fit_policy(spec, examples, policy_id="job.relevance.fit", version="1.0.0")
    policy = Policy(**fit.policy)
    assert policy.spec_id == spec.id and policy.fit_set_hash == fit.policy["fit_set_hash"]
    cascade = Cascade(spec, policy, _backends(suite, "job.relevance"))
    rec = cascade.evaluate({"case": "jr-clear-match", "location": "New York",
                            "family": "swe", "signal": 0.9})
    assert rec.policy_hash == policy.content_hash()


def test_cascade_records_pass_audit_and_persist():
    suite = _suite()
    spec = suite.specs["job.relevance"]
    cascade = Cascade(spec, _policy_for(suite, "job.relevance"),
                      _backends(suite, "job.relevance"))
    records = [cascade.evaluate(sc.state) for sc in suite.scenarios
               if sc.spec_id == "job.relevance"]
    assert audit_records(records, {"job.relevance": spec}) == []
    store = Store(":memory:")
    store.register_spec(spec)
    for r in records:
        store.save_record(r)
    assert len(store.list_records("job.relevance")) == len(records) == 18
