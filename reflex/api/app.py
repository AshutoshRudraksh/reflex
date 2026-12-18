"""FastAPI application for the Reflex decision runtime (design doc S5).

Endpoints:

- ``POST /v1/decisions/{spec_id}:evaluate`` — evaluate a state against a
  registered spec, persist the DecisionRecord, and return it. A repeated
  ``idempotency_key`` for the same spec returns the stored record instead
  of re-evaluating.
- ``POST /v1/outcomes`` — attach an Outcome to a known decision (201;
  404 if the decision is unknown).
- ``POST /v1/policies:fit`` — registration seam for caller-fitted policies.
  The fitting math itself lives in the calibration PR; this endpoint only
  registers the fitted payload via ``Store.register_policy_json`` so a
  policy version is pinned and immutable once published.
- ``GET /v1/metrics/{spec_id}`` — decision/acceptance/coverage/outcome
  counts computed from the store.
- ``POST /v1/replays`` — re-run the runner over a list of states for a
  spec, returning (and persisting) fresh DecisionRecords.

Unknown spec ids return 404 on every endpoint. Evaluation is composed
through the stopgap ``reflex.api.runner`` until the cascade PR lands.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from reflex.api.runner import run_decision
from reflex.core.backend import Backend
from reflex.core.records import DecisionRecord, Outcome
from reflex.core.spec import DecisionSpec
from reflex.storage import Store


class EvaluateRequest(BaseModel):
    state: dict[str, Any]
    tenant: str | None = None
    idempotency_key: str | None = None


class FitPolicyRequest(BaseModel):
    spec_id: str
    policy_id: str
    version: str
    payload: dict[str, Any]


class ReplayRequest(BaseModel):
    spec_id: str
    states: list[dict[str, Any]]


def create_app(store: Store) -> FastAPI:
    app = FastAPI(title="Reflex", version="0.1.0")
    app.state.store = store
    # spec_id -> (DecisionSpec, {tier: Backend})
    registry: dict[str, tuple[DecisionSpec, dict[str, Backend]]] = {}
    app.state.registry = registry
    # (spec_id, idempotency_key) -> decision_id
    idempotency: dict[tuple[str, str], str] = {}
    app.state.idempotency = idempotency

    def register_decision(
        spec: DecisionSpec, backends: dict[str, Backend]
    ) -> None:
        """Register a spec and its backends for evaluation; also persist
        the spec in the store (immutable registration)."""
        store.register_spec(spec)
        registry[spec.id] = (spec, dict(backends))

    app.state.register_decision = register_decision
    app.register_decision = register_decision  # type: ignore[attr-defined]

    def _known_spec(spec_id: str) -> tuple[DecisionSpec, dict[str, Backend]]:
        entry = registry.get(spec_id)
        if entry is not None:
            return entry
        for spec in store.specs():
            if spec.id == spec_id:
                # Known in the store but no backends registered in memory.
                return spec, {}
        raise HTTPException(status_code=404, detail=f"unknown spec {spec_id}")

    @app.post("/v1/decisions/{spec_id}:evaluate")
    def evaluate(spec_id: str, body: EvaluateRequest) -> dict[str, Any]:
        spec, backends = _known_spec(spec_id)
        if body.idempotency_key is not None:
            prior_id = idempotency.get((spec_id, body.idempotency_key))
            if prior_id is not None:
                prior = store.get_record(prior_id)
                if prior is not None:
                    return prior.model_dump(mode="json")
        record = run_decision(spec, backends, body.state, tenant=body.tenant or "default")
        store.save_record(record)
        if body.idempotency_key is not None:
            idempotency[(spec_id, body.idempotency_key)] = record.decision_id
        return record.model_dump(mode="json")

    @app.post("/v1/outcomes", status_code=201)
    def post_outcome(outcome: Outcome) -> dict[str, Any]:
        try:
            store.attach_outcome(outcome)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"unknown decision {outcome.decision_id}")
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        return outcome.model_dump(mode="json")

    @app.post("/v1/policies:fit", status_code=201)
    def fit_policy(body: FitPolicyRequest) -> dict[str, Any]:
        _known_spec(body.spec_id)
        try:
            digest = store.register_policy_json(
                body.policy_id, body.version, body.spec_id, body.payload
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        return {
            "policy_id": body.policy_id,
            "version": body.version,
            "spec_id": body.spec_id,
            "hash": digest,
        }

    @app.get("/v1/metrics/{spec_id}")
    def metrics(spec_id: str) -> dict[str, Any]:
        _known_spec(spec_id)
        records = store.list_records(spec_id)
        decisions = len(records)
        accepted = sum(1 for r in records if r.accepted)
        outcomes_attached = sum(len(store.outcomes_for(r.decision_id)) for r in records)
        return {
            "spec_id": spec_id,
            "decisions": decisions,
            "accepted": accepted,
            "coverage": (accepted / decisions) if decisions else 0.0,
            "outcomes_attached": outcomes_attached,
        }

    @app.post("/v1/replays")
    def replay(body: ReplayRequest) -> list[dict[str, Any]]:
        spec, backends = _known_spec(body.spec_id)
        out: list[dict[str, Any]] = []
        for state in body.states:
            record = run_decision(spec, backends, state)
            store.save_record(record)
            out.append(record.model_dump(mode="json"))
        return out

    return app


__all__ = ["create_app", "DecisionRecord"]
