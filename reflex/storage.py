"""SQLite storage for specs, policies, records, and outcomes (design doc S5).

Append-only / immutable at the ``Store`` API boundary (no update or delete
methods are exposed; enforced by ``Store`` and unique constraints rather than
SQLite triggers against direct DB-file writes):

- A spec (or policy) is identified by ``(id, version)``. Re-registering the
  same id+version with identical content is a no-op; re-registering it with
  different content raises ``ValueError`` — a published version never changes.
- Records are insert-only: a duplicate ``decision_id`` raises ``ValueError``.
- Outcomes may only attach to a known decision (``KeyError`` otherwise) and
  a duplicate ``outcome_id`` raises ``ValueError``.

Only the standard library (``sqlite3``) is used. ``Store(":memory:")`` gives
an ephemeral store for tests.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from reflex.core.hashing import content_hash
from reflex.core.records import DecisionRecord, Outcome
from reflex.core.spec import DecisionSpec

_SCHEMA = """
CREATE TABLE IF NOT EXISTS specs (
    spec_id TEXT NOT NULL,
    version TEXT NOT NULL,
    hash TEXT NOT NULL,
    json TEXT NOT NULL,
    PRIMARY KEY (spec_id, version)
);
CREATE TABLE IF NOT EXISTS policies (
    policy_id TEXT NOT NULL,
    version TEXT NOT NULL,
    spec_id TEXT NOT NULL,
    hash TEXT NOT NULL,
    json TEXT NOT NULL,
    PRIMARY KEY (policy_id, version)
);
CREATE TABLE IF NOT EXISTS records (
    decision_id TEXT PRIMARY KEY,
    spec_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outcomes (
    outcome_id TEXT PRIMARY KEY,
    decision_id TEXT NOT NULL,
    json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_records_spec_ts ON records(spec_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_outcomes_decision ON outcomes(decision_id);
"""


def _dump(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


class Store:
    """SQLite-backed append-only store."""

    def __init__(self, path: str):
        self.path = path
        # check_same_thread=False: FastAPI/TestClient may use another thread.
        self._conn = sqlite3.connect(path, check_same_thread=False)
        if path != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    # -- specs -----------------------------------------------------------
    def register_spec(self, spec: DecisionSpec) -> str:
        """Insert ``spec``; return its content hash.

        Same id+version + same hash is a no-op; same id+version with a
        different hash raises ValueError (specs are immutable).
        """
        digest = spec.content_hash()
        row = self._conn.execute(
            "SELECT hash FROM specs WHERE spec_id = ? AND version = ?",
            (spec.id, spec.version),
        ).fetchone()
        if row is not None:
            if row[0] != digest:
                raise ValueError(
                    f"spec {spec.id}@{spec.version} already registered with a different hash"
                )
            return digest
        self._conn.execute(
            "INSERT INTO specs (spec_id, version, hash, json) VALUES (?, ?, ?, ?)",
            (spec.id, spec.version, digest, _dump(spec.model_dump(mode="json"))),
        )
        self._conn.commit()
        return digest

    def specs(self) -> list[DecisionSpec]:
        rows = self._conn.execute(
            "SELECT json FROM specs ORDER BY spec_id, version"
        ).fetchall()
        return [DecisionSpec.model_validate_json(r[0]) for r in rows]

    # -- policies ----------------------------------------------------------
    def register_policy_json(
        self, policy_id: str, version: str, spec_id: str, payload: dict[str, Any]
    ) -> str:
        """Register a caller-fitted policy payload; return its content hash.

        Same immutability rule as specs: identical re-registration is a
        no-op, different content under the same id+version raises ValueError.
        """
        doc = {
            "policy_id": policy_id,
            "version": version,
            "spec_id": spec_id,
            "payload": payload,
        }
        digest = content_hash(doc)
        row = self._conn.execute(
            "SELECT hash FROM policies WHERE policy_id = ? AND version = ?",
            (policy_id, version),
        ).fetchone()
        if row is not None:
            if row[0] != digest:
                raise ValueError(
                    f"policy {policy_id}@{version} already registered with a different hash"
                )
            return digest
        self._conn.execute(
            "INSERT INTO policies (policy_id, version, spec_id, hash, json) VALUES (?, ?, ?, ?, ?)",
            (policy_id, version, spec_id, digest, _dump(doc)),
        )
        self._conn.commit()
        return digest

    # -- records -----------------------------------------------------------
    def save_record(self, record: DecisionRecord) -> None:
        """Insert ``record``; a duplicate decision_id raises ValueError."""
        try:
            self._conn.execute(
                "INSERT INTO records (decision_id, spec_id, timestamp, json) VALUES (?, ?, ?, ?)",
                (
                    record.decision_id,
                    record.spec_id,
                    record.timestamp,
                    _dump(record.model_dump(mode="json")),
                ),
            )
        except sqlite3.IntegrityError:
            raise ValueError(f"record {record.decision_id} already exists") from None
        self._conn.commit()

    def save_records(self, records: list[DecisionRecord]) -> None:
        """Insert multiple records in a single transaction."""
        if not records:
            return
        try:
            self._conn.executemany(
                "INSERT INTO records (decision_id, spec_id, timestamp, json) VALUES (?, ?, ?, ?)",
                [
                    (
                        r.decision_id,
                        r.spec_id,
                        r.timestamp,
                        _dump(r.model_dump(mode="json")),
                    )
                    for r in records
                ],
            )
        except sqlite3.IntegrityError:
            self._conn.rollback()
            raise ValueError("duplicate decision_id in batch") from None
        self._conn.commit()

    def get_record(self, decision_id: str) -> DecisionRecord | None:
        row = self._conn.execute(
            "SELECT json FROM records WHERE decision_id = ?", (decision_id,)
        ).fetchone()
        if row is None:
            return None
        return DecisionRecord.model_validate_json(row[0])

    def list_records(self, spec_id: str | None = None) -> list[DecisionRecord]:
        """All records (optionally for one spec), in timestamp order."""
        if spec_id is None:
            rows = self._conn.execute(
                "SELECT json FROM records ORDER BY timestamp ASC, rowid ASC"
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT json FROM records WHERE spec_id = ? ORDER BY timestamp ASC, rowid ASC",
                (spec_id,),
            ).fetchall()
        return [DecisionRecord.model_validate_json(r[0]) for r in rows]

    # -- outcomes ----------------------------------------------------------
    def attach_outcome(self, outcome: Outcome) -> None:
        """Attach ``outcome`` to its decision.

        Raises KeyError if the decision is unknown, ValueError on a
        duplicate outcome_id.
        """
        known = self._conn.execute(
            "SELECT 1 FROM records WHERE decision_id = ?", (outcome.decision_id,)
        ).fetchone()
        if known is None:
            raise KeyError(f"unknown decision {outcome.decision_id}")
        dup = self._conn.execute(
            "SELECT 1 FROM outcomes WHERE outcome_id = ?", (outcome.outcome_id,)
        ).fetchone()
        if dup is not None:
            raise ValueError(f"outcome {outcome.outcome_id} already exists")
        self._conn.execute(
            "INSERT INTO outcomes (outcome_id, decision_id, json) VALUES (?, ?, ?)",
            (outcome.outcome_id, outcome.decision_id, _dump(outcome.model_dump(mode="json"))),
        )
        self._conn.commit()

    def outcomes_for(self, decision_id: str) -> list[Outcome]:
        rows = self._conn.execute(
            "SELECT json FROM outcomes WHERE decision_id = ? ORDER BY rowid ASC",
            (decision_id,),
        ).fetchall()
        return [Outcome.model_validate_json(r[0]) for r in rows]

    def count_outcomes_for_spec(self, spec_id: str) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) FROM outcomes o JOIN records r ON o.decision_id = r.decision_id WHERE r.spec_id = ?",
            (spec_id,),
        ).fetchone()
        return int(row[0]) if row is not None else 0
