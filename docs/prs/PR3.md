# PR3 — Storage + API + CLI + TypeScript client

**Branch:** `pr3-storage-api` (based on `pr1-scaffold-core`)
**Design doc:** S5 (interfaces, repository shape) + the storage/observability
surface: persisted specs/policies/records/outcomes and per-spec metrics.

## What it does

- **Stopgap runner** (`reflex/api/runner.py`): composes evaluation without
  importing `reflex.core.policy` / `reflex.core.cascade` (built in a parallel
  PR, absent from this worktree). Runs tiers in `spec.tiers` order over
  `spec.project_state(...)`, validates answers with
  `reflex.core.validation.validate_answer`, stops at the first valid answer
  or a hard result (`metadata["hard"]`), and builds a `DecisionRecord`.
  This runner is a stopgap the cascade PR supersedes — stated in its module
  docstring.
- **SQLite storage** (`reflex/storage.py`, stdlib `sqlite3` only): tables
  `specs`, `policies`, `records`, `outcomes`. Append-only/immutable:
  re-registering a spec or policy id+version with different content raises
  `ValueError` (identical re-registration is a no-op); duplicate
  `decision_id` / `outcome_id` raise `ValueError`; attaching an outcome to
  an unknown decision raises `KeyError`. `Store(path)` accepts `":memory:"`.
- **HTTP API** (`reflex/api/app.py`): `create_app(store)` with an in-memory
  registry (`app.state.register_decision(spec, backends)`, also persisted
  via `store.register_spec`). Endpoints per S5:
  `POST /v1/decisions/{spec_id}:evaluate` (persists the record;
  `idempotency_key` returns the stored record on repeat),
  `POST /v1/outcomes` (201; 404 unknown decision; 409 duplicate),
  `POST /v1/policies:fit` (201; registration seam only — fitting math lives
  in the calibration PR; 409 on immutable-version conflict),
  `GET /v1/metrics/{spec_id}` (`decisions`, `accepted`, `coverage`,
  `outcomes_attached`, computed from the store),
  `POST /v1/replays` (re-runs the runner over states, persists and returns
  fresh records). Unknown spec → 404 everywhere.
- **CLI** (`reflex/cli.py`): `reflex evaluate --spec spec.json --state
  state.json [--rules rules.json]` prints the DecisionRecord JSON to
  stdout; `reflex serve --host --port` lazily imports uvicorn and serves
  `create_app` over a fresh file-backed `Store("reflex.db")`.
- **TypeScript client** (`ts/client.ts`, `ts/tsconfig.json`):
  `ReflexClient(baseUrl)` with `evaluate` (string idempotency key or
  options object), `postOutcome`, `fitPolicy`, `metrics`, and `replay`,
  typed against `ts/reflex.ts`. tsconfig: strict, ES2022, ESNext modules,
  `noEmit`.

## Test evidence

`~/workspace/.venvs/reflex/bin/python -m pytest tests/ -q` from the worktree root:

```
31 passed, 1 warning in 1.38s
```

(11 pre-existing PR1 tests + 20 new: 10 storage, 8 API, 2 CLI. The one
warning is Starlette's `httpx` TestClient deprecation notice.)

TypeScript: `cd ts && npx -y -p typescript tsc --noEmit -p tsconfig.json`
→ exit 0, no errors (typescript 7.1.2 fetched via npx).

## Simplifications (recorded, not hidden)

- **Stopgap runner semantics:** `accepted` = a valid answer was found;
  `action` = `BLOCK` if that answer was hard, `ALLOW` if accepted, `ASK`
  if none, and always `None` in shadow mode. No policy/risk gating — that
  is the cascade + policy PR's job.
- **Idempotency** is kept in an in-memory map on `app.state`
  (`(spec_id, key) -> decision_id`); it does not survive a process restart.
  The records themselves are durable in the store.
- **Policies:fit does no fitting.** It only registers a caller-fitted
  payload immutably; calibration owns the math.
- A spec known to the store but not registered in memory evaluates with
  no backends (every tier abstains by absence) rather than 404ing;
  registered specs are the normal path.
- Metrics are computed by scanning the store's records for the spec —
  correct at this scale, not an indexed aggregate.
