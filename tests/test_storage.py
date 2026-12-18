import pytest

from reflex.core.records import DecisionRecord, Outcome
from reflex.core.spec import DecisionSpec
from reflex.storage import Store


def score_spec(**kw):
    base = dict(id="job.relevance", version="1.0.0", type="score", range=(0.0, 1.0))
    base.update(kw)
    return DecisionSpec(**base)


def make_record(decision_id="d1", timestamp="2026-01-01T00:00:00+00:00", **kw):
    base = dict(
        decision_id=decision_id,
        timestamp=timestamp,
        spec_id="job.relevance",
        spec_version="1.0.0",
        spec_hash="abc",
        state_hash="def",
        feature_manifest=["title"],
        attempts=[],
    )
    base.update(kw)
    return DecisionRecord(**base)


def make_outcome(outcome_id="o1", decision_id="d1"):
    return Outcome(
        outcome_id=outcome_id,
        decision_id=decision_id,
        label=0.5,
        source="test",
        observed_at="2026-01-02T00:00:00+00:00",
    )


@pytest.fixture()
def store():
    s = Store(":memory:")
    yield s
    s.close()


def test_spec_roundtrip(store):
    spec = score_spec()
    store.register_spec(spec)
    specs = store.specs()
    assert specs == [spec]
    assert specs[0].content_hash() == spec.content_hash()


def test_spec_reregister_same_is_noop(store):
    spec = score_spec()
    store.register_spec(spec)
    store.register_spec(spec)  # identical: no error
    assert store.specs() == [spec]


def test_spec_immutability_violation_raises(store):
    store.register_spec(score_spec())
    with pytest.raises(ValueError):
        store.register_spec(score_spec(risk_target=0.01))


def test_policy_immutability(store):
    store.register_policy_json("p1", "1", "job.relevance", {"threshold": 0.5})
    store.register_policy_json("p1", "1", "job.relevance", {"threshold": 0.5})
    with pytest.raises(ValueError):
        store.register_policy_json("p1", "1", "job.relevance", {"threshold": 0.9})


def test_record_roundtrip(store):
    rec = make_record()
    store.save_record(rec)
    assert store.get_record("d1") == rec
    assert store.get_record("missing") is None


def test_record_duplicate_raises(store):
    store.save_record(make_record())
    with pytest.raises(ValueError):
        store.save_record(make_record())


def test_list_records_timestamp_order(store):
    store.save_record(make_record("d2", "2026-01-03T00:00:00+00:00"))
    store.save_record(make_record("d1", "2026-01-01T00:00:00+00:00"))
    store.save_record(make_record("d3", "2026-01-02T00:00:00+00:00", spec_id="other"))
    assert [r.decision_id for r in store.list_records()] == ["d1", "d3", "d2"]
    assert [r.decision_id for r in store.list_records("job.relevance")] == ["d1", "d2"]


def test_attach_outcome_and_read_back(store):
    store.save_record(make_record())
    store.attach_outcome(make_outcome())
    outcomes = store.outcomes_for("d1")
    assert outcomes == [make_outcome()]


def test_attach_outcome_unknown_decision_raises(store):
    with pytest.raises(KeyError):
        store.attach_outcome(make_outcome(decision_id="nope"))


def test_attach_outcome_duplicate_raises(store):
    store.save_record(make_record())
    store.attach_outcome(make_outcome())
    with pytest.raises(ValueError):
        store.attach_outcome(make_outcome())
