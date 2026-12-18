"""Compiler tests (design doc S4): the head learns the separation present
in the job-watcher data, and the promotion gate passes a good head and
rejects a bad one."""

import importlib.util
import json
import sys
from pathlib import Path

from reflex.compiler import LocalHeadBackend, promotion_gate, train_head
from reflex.core.spec import DecisionSpec
from reflex.core.validation import validate_answer

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "job-watcher"
POSTINGS = {p["id"]: p for p in json.loads((EXAMPLE / "data" / "postings.json").read_text())}
OUTCOMES = json.loads((EXAMPLE / "data" / "outcomes.json").read_text())
POSITIVE = {"saved", "applied", "interview"}


def _examples():
    return [(POSTINGS[o["posting_id"]], o["outcome"] in POSITIVE) for o in OUTCOMES]


def test_head_separates_clear_cases():
    head = train_head(_examples())
    scores = {pid: head.score(p) for pid, p in POSTINGS.items()}
    # every posting with a positive outcome outscores every dismissed one
    pos = [scores[o["posting_id"]] for o in OUTCOMES if o["outcome"] in POSITIVE]
    neg = [scores[o["posting_id"]] for o in OUTCOMES if o["outcome"] not in POSITIVE]
    assert min(pos) > max(neg)


def test_gate_passes_trained_head_and_rejects_chance_head():
    examples = _examples()
    head = train_head(examples)
    report = promotion_gate(head, examples, threshold=0.6, risk_target=0.10)
    assert report.passed, report.reasons
    # an untrained head (single example of each class) must not pass
    weak = train_head([(POSTINGS[OUTCOMES[0]["posting_id"]], True),
                       (POSTINGS[OUTCOMES[1]["posting_id"]], False)])
    weak_report = promotion_gate(weak, examples, threshold=0.6, risk_target=0.10)
    assert not weak_report.passed


def test_head_backend_honors_contract():
    head = train_head(_examples())
    backend = LocalHeadBackend(head)
    spec = DecisionSpec(id="job.relevance", version="1.0.0", type="score",
                        range=(0.0, 1.0), tiers=["local"], mode="active")
    result = backend.decide(spec, POSTINGS[OUTCOMES[0]["posting_id"]], 1000)
    validate_answer(spec, result.answer)
    assert result.metadata["head_hash"] == head.content_hash()
    # deterministic: same state, same answer
    again = backend.decide(spec, POSTINGS[OUTCOMES[0]["posting_id"]], 1000)
    assert again.answer == result.answer


def test_training_is_deterministic():
    a, b = train_head(_examples()), train_head(_examples())
    assert a.content_hash() == b.content_hash()
