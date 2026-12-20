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
through the production ``reflex.core.cascade.Cascade`` (v0.2 A2; the
stopgap ``reflex.api.runner`` mirror was deleted in PR11). Registered
cascades emit every record to the app AuditLog, and
``GET /v1/metrics/{spec_id}`` surfaces the PR4 audit invariants over
the persisted records.
"""

from __future__ import annotations

from collections import OrderedDict
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from reflex.core.backend import Backend
from reflex.core.cascade import Cascade
from reflex.core.policy import Policy
from reflex.core.records import DecisionRecord, Outcome
from reflex.core.spec import DecisionSpec
from reflex.observability import AuditLog, audit_records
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


def create_app(
    store: Store,
    *,
    max_audit_entries: int | None = 10_000,
    max_idempotency_keys: int | None = 10_000,
) -> FastAPI:
    if max_idempotency_keys is not None and max_idempotency_keys < 0:
        raise ValueError("max_idempotency_keys must be >= 0")
    app = FastAPI(title="Reflex", version="0.1.0")
    app.state.store = store
    # spec_id -> (DecisionSpec, {tier: Backend})
    registry: dict[str, tuple[DecisionSpec, dict[str, Backend]]] = {}
    app.state.registry = registry
    # (spec_id, idempotency_key) -> decision_id (bounded LRU)
    idempotency: OrderedDict[tuple[str, str], str] = OrderedDict()
    app.state.idempotency = idempotency
    # v0.2 A2: one AuditLog for every cascade this app composes, and one
    # Cascade per registered spec — the single production path.
    audit_log = AuditLog(max_entries=max_audit_entries)
    app.state.audit_log = audit_log
    cascades: dict[str, Cascade] = {}
    app.state.cascades = cascades

    def register_decision(
        spec: DecisionSpec,
        backends: dict[str, Backend],
        policy: Policy | None = None,
    ) -> None:
        """Register a spec and its backends for evaluation; also persist
        the spec in the store (immutable registration).

        The decision runs through a production Cascade wired to the
        app AuditLog. With no policy the cascade is in cold start:
        proposals are recorded but never accepted (S4).
        """
        store.register_spec(spec)
        registry[spec.id] = (spec, dict(backends))
        cascades[spec.id] = Cascade(
            spec, policy, dict(backends), audit_log=audit_log, max_idempotency_keys=max_idempotency_keys
        )

    app.state.register_decision = register_decision
    app.register_decision = register_decision  # type: ignore[attr-defined]

    def _cascade_for(spec_id: str) -> Cascade:
        spec, backends = _known_spec(spec_id)
        cascade = cascades.get(spec_id)
        if cascade is None:
            # Spec known only via the store: cold-start cascade.
            cascade = Cascade(spec, None, backends, audit_log=audit_log, max_idempotency_keys=max_idempotency_keys)
            cascades[spec_id] = cascade
        return cascade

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
            idem_key = (spec_id, body.idempotency_key)
            prior_id = idempotency.get(idem_key)
            if prior_id is not None:
                idempotency.move_to_end(idem_key)
                prior = store.get_record(prior_id)
                if prior is not None:
                    return prior.model_dump(mode="json")
        record = _cascade_for(spec_id).evaluate(
            body.state, tenant=body.tenant or "default"
        )
        store.save_record(record)
        if body.idempotency_key is not None and max_idempotency_keys != 0:
            idem_key = (spec_id, body.idempotency_key)
            idempotency[idem_key] = record.decision_id
            idempotency.move_to_end(idem_key)
            if max_idempotency_keys is not None:
                while len(idempotency) > max_idempotency_keys:
                    idempotency.popitem(last=False)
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
        spec, _backends = _known_spec(spec_id)
        records = store.list_records(spec_id)
        decisions = len(records)
        accepted = sum(1 for r in records if r.accepted)
        outcomes_attached = store.count_outcomes_for_spec(spec_id)
        # PR4 audit, surfaced (v0.2 A2 / Grok catch A2.2): the persisted
        # records for this spec, checked against the audit invariants.
        violations = audit_records(records, {spec_id: spec})
        return {
            "spec_id": spec_id,
            "decisions": decisions,
            "accepted": accepted,
            "coverage": (accepted / decisions) if decisions else 0.0,
            "outcomes_attached": outcomes_attached,
            "audit": {
                "records_audited": decisions,
                "violations": violations,
            },
        }

    @app.post("/v1/replays")
    def replay(body: ReplayRequest) -> list[dict[str, Any]]:
        _known_spec(body.spec_id)
        cascade = _cascade_for(body.spec_id)
        records = [cascade.evaluate(state) for state in body.states]
        store.save_records(records)
        return [r.model_dump(mode="json") for r in records]

    return app


__all__ = ["create_app", "DecisionRecord"]
