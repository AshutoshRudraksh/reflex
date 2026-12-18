"""Acceptance tests for the job-watcher MVP (design doc S8).

The example lives in a hyphenated directory (not an importable package),
so its modules are loaded by file path here.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "job-watcher"


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, EXAMPLE / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


evaluate = _load("job_watcher_evaluate", "evaluate.py")

POSTINGS = json.loads((EXAMPLE / "data" / "postings.json").read_text(encoding="utf-8"))
OUTCOMES = json.loads((EXAMPLE / "data" / "outcomes.json").read_text(encoding="utf-8"))
SCHEMA = json.loads((ROOT / "schemas" / "decision-record.schema.json").read_text(encoding="utf-8"))


def _assert_schema_valid(record) -> None:
    from reflex.core.records import DecisionRecord

    dumped = json.loads(record.model_dump_json())
    for key in SCHEMA["required"]:
        assert key in dumped, f"record missing required schema field {key}"
    # Round-trip through the pydantic contract that generated the schema.
    DecisionRecord.model_validate(dumped)


def _posting_id(record) -> str:
    return record.decision_id.removeprefix("decision-")


def test_same_spec_runs_unchanged_across_two_backend_configurations():
    profile = evaluate.load_profile()
    spec_a, records_a = evaluate.evaluate_all(POSTINGS)  # rules + local
    spec_b, records_b = evaluate.evaluate_all(
        POSTINGS, backends=evaluate.local_only_backends(profile)
    )
    assert spec_a.content_hash() == spec_b.content_hash()
    assert len(records_a) == len(POSTINGS) and len(records_b) == len(POSTINGS)
    for record in records_a + records_b:
        _assert_schema_valid(record)


def test_shadow_mode_cannot_suppress_a_posting():
    spec, records = evaluate.evaluate_all(POSTINGS)
    assert spec.mode.value == "shadow"
    review_ids = {_posting_id(r) for r in records}
    assert review_ids == {p["id"] for p in POSTINGS}


def test_every_record_links_to_an_outcome_or_unlabeled_state():
    _, records = evaluate.evaluate_all(POSTINGS)
    labeled_ids = {o["posting_id"] for o in OUTCOMES}
    seen_labeled, seen_unlabeled = set(), set()
    for record in records:
        pid = _posting_id(record)
        if pid in labeled_ids:
            seen_labeled.add(pid)
        else:
            seen_unlabeled.add(pid)  # explicit unlabeled state
    assert seen_labeled == labeled_ids
    assert seen_labeled | seen_unlabeled == {p["id"] for p in POSTINGS}
    assert len(seen_unlabeled) == len(POSTINGS) - len(labeled_ids)


def test_replay_determinism():
    profile = evaluate.load_profile()
    spec = evaluate.build_spec("shadow")
    backends = evaluate.default_backends(profile)
    for posting in POSTINGS:
        first = evaluate.evaluate_posting(spec, backends, posting)
        second = evaluate.evaluate_posting(spec, backends, posting)
        assert first.answer == second.answer
        assert [a.answer for a in first.attempts] == [a.answer for a in second.attempts]
        assert [a.abstained for a in first.attempts] == [a.abstained for a in second.attempts]


def test_removing_rules_backend_leaves_functioning_local_workflow():
    profile = evaluate.load_profile()
    _, records = evaluate.evaluate_all(
        POSTINGS, backends=evaluate.local_only_backends(profile)
    )
    assert len(records) == len(POSTINGS)
    for record in records:
        _assert_schema_valid(record)
        assert record.answer is not None
        assert 0.0 <= record.answer <= 1.0
