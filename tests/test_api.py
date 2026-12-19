import pytest
from fastapi.testclient import TestClient

from reflex.adapters.rules import RulesBackend
from reflex.api.app import create_app
from reflex.core.policy import Policy
from reflex.core.spec import DecisionSpec
from reflex.storage import Store

RULES = [
    {"field": "country", "op": "eq", "value": "XX", "answer": False, "hard": True, "name": "blocked-country"},
    {"field": "title", "op": "exists", "answer": True, "name": "has-title"},
]


def bool_spec(**kw):
    base = dict(id="gate.check", version="1.0.0", type="boolean", mode="active")
    base.update(kw)
    return DecisionSpec(**base)


@pytest.fixture()
def client_and_store():
    store = Store(":memory:")
    app = create_app(store)
    spec = bool_spec()
    # v0.2 A2: the API now runs the production Cascade, which never
    # accepts without a policy (the deleted api/runner mirror accepted
    # unconditionally). The fixture registers the accepting policy the
    # old mirror implied; assertions below are unchanged.
    policy = Policy(
        id="gate-policy", version="1", spec_id="gate.check",
        accept_answers=[True],
    )
    app.state.register_decision(spec, {"rules": RulesBackend(RULES)}, policy)
    return TestClient(app), store


def test_evaluate_returns_record_and_persists(client_and_store):
    client, store = client_and_store
    resp = client.post("/v1/decisions/gate.check:evaluate", json={"state": {"title": "Eng"}})
    assert resp.status_code == 200
    body = resp.json()
    assert body["spec_id"] == "gate.check"
    assert body["accepted"] is True
    assert body["answer"] is True
    assert body["action"] == "allow"
    saved = store.get_record(body["decision_id"])
    assert saved is not None
    assert saved.answer is True


def test_evaluate_hard_rule_blocks(client_and_store):
    client, _ = client_and_store
    resp = client.post(
        "/v1/decisions/gate.check:evaluate",
        json={"state": {"title": "Eng", "country": "XX"}},
    )
    body = resp.json()
    assert body["accepted"] is True
    assert body["answer"] is False
    assert body["action"] == "block"


def test_evaluate_idempotent(client_and_store):
    client, store = client_and_store
    payload = {"state": {"title": "Eng"}, "idempotency_key": "k-1"}
    first = client.post("/v1/decisions/gate.check:evaluate", json=payload).json()
    second = client.post("/v1/decisions/gate.check:evaluate", json=payload).json()
    assert second["decision_id"] == first["decision_id"]
    assert len(store.list_records("gate.check")) == 1


def test_outcome_post_and_metrics(client_and_store):
    client, _ = client_and_store
    record = client.post(
        "/v1/decisions/gate.check:evaluate", json={"state": {"title": "Eng"}}
    ).json()
    resp = client.post(
        "/v1/outcomes",
        json={
            "outcome_id": "o1",
            "decision_id": record["decision_id"],
            "label": True,
            "source": "test",
            "observed_at": "2026-01-02T00:00:00+00:00",
        },
    )
    assert resp.status_code == 201
    metrics = client.get("/v1/metrics/gate.check").json()
    assert metrics == {
        "spec_id": "gate.check",
        "decisions": 1,
        "accepted": 1,
        "coverage": 1.0,
        "outcomes_attached": 1,
        # v0.2 A2: /v1/metrics now surfaces the PR4 audit (Grok catch
        # A2.2). The one record produced is audit-clean.
        "audit": {"records_audited": 1, "violations": []},
    }


def test_outcome_unknown_decision_404(client_and_store):
    client, _ = client_and_store
    resp = client.post(
        "/v1/outcomes",
        json={
            "outcome_id": "oX",
            "decision_id": "nope",
            "label": True,
            "source": "test",
            "observed_at": "2026-01-02T00:00:00+00:00",
        },
    )
    assert resp.status_code == 404


def test_unknown_spec_404(client_and_store):
    client, _ = client_and_store
    assert client.post("/v1/decisions/nope:evaluate", json={"state": {}}).status_code == 404
    assert client.get("/v1/metrics/nope").status_code == 404
    assert client.post("/v1/replays", json={"spec_id": "nope", "states": []}).status_code == 404
    assert (
        client.post(
            "/v1/policies:fit",
            json={"spec_id": "nope", "policy_id": "p", "version": "1", "payload": {}},
        ).status_code
        == 404
    )


def test_policies_fit_registers(client_and_store):
    client, _ = client_and_store
    resp = client.post(
        "/v1/policies:fit",
        json={"spec_id": "gate.check", "policy_id": "p1", "version": "1", "payload": {"t": 0.5}},
    )
    assert resp.status_code == 201
    assert resp.json()["policy_id"] == "p1"
    assert resp.json()["hash"]
    conflict = client.post(
        "/v1/policies:fit",
        json={"spec_id": "gate.check", "policy_id": "p1", "version": "1", "payload": {"t": 0.9}},
    )
    assert conflict.status_code == 409


def test_replay_returns_records(client_and_store):
    client, store = client_and_store
    resp = client.post(
        "/v1/replays",
        json={"spec_id": "gate.check", "states": [{"title": "A"}, {"country": "XX"}, {}]},
    )
    assert resp.status_code == 200
    records = resp.json()
    assert len(records) == 3
    assert records[0]["answer"] is True
    assert records[1]["action"] == "block"
    assert records[2]["accepted"] is False
    assert len(store.list_records("gate.check")) == 3
