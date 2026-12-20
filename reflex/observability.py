"""Observability + audit for the Reflex decision runtime (design doc S5, S7).

Two surfaces:

- ``compute_metrics`` aggregates DecisionRecords (+ Outcomes) into the
  evaluation metrics of S7: coverage, abstention, fallback, invalid-output
  rate, latency percentiles, cost, and selective risk against labeled
  outcomes.
- ``audit_records`` checks the formal audit invariants of S5 over a set of
  records: an accepted answer always traces to a valid attempt, totals cover
  all attempts, spec hashes pin the spec that ran, and no trace is empty.
- ``AuditLog`` is an append-only JSON-lines writer for categorical decision
  metadata only. It never writes raw state or answers: the telemetry
  boundary of S5 keeps payloads out of the audit stream.
"""

from __future__ import annotations

import json
import math
import weakref
from collections import deque
from enum import Enum
from pathlib import Path
from typing import Any, TextIO

from pydantic import BaseModel, ConfigDict

from reflex.core.records import DecisionRecord, Outcome, TierAttempt
from reflex.core.spec import Action, DecisionSpec, Fallback, Mode
from reflex.core.validation import InvalidAnswer, validate_answer

_EPS = 1e-9

#: Named exception to audit invariant (c) — P2 fail-open semantics
#: (design doc fallback rules): a fail_open spec whose tiers produced
#: no valid answer yields action="allow" with accepted=False and
#: answer=None. That record is the documented fail-open disposition,
#: NOT an unauthorized allow, so invariant (c) does not fire for it.
#: The exception is deliberately narrow: it requires the spec to be
#: known, its fallback to be fail_open, and the record to carry no
#: answer. Any other allow-without-acceptance is a violation.
FAIL_OPEN_ALLOW_EXCEPTION = "fail-open-allow"

#: Named exception to audit invariant (h) — PR2 hard-terminal
#: semantics: a valid answer carrying metadata["hard"] is accepted as
#: a terminal BLOCK by construction, regardless of policy, including
#: with no policy at all. Such a record legitimately has
#: policy_hash=None; the accepting attempt carries hard=True.
HARD_TERMINAL_EXCEPTION = "hard-terminal-accept"

#: Named exception to audit invariant (i) — the policy-less
#: dispositions of S4 cold start / S3 fallback: a cascade running with
#: NO policy produces records with policy_id / policy_version /
#: policy_hash all None that are either proposals (action="ask",
#: accepted=False, carrying the proposed answer) or pure fallback
#: records (accepted=False, answer=None — no tier produced an answer,
#: so the action is the spec's declared fallback). Both shapes are
#: documented behavior. (A record forged by a non-cascade path into
#: exactly these shapes is indistinguishable from a genuine
#: policy-less record by content alone — which is precisely why A2
#: deletes the non-cascade paths instead of asking the audit to solve
#: a provenance problem. Every shape the deleted paths actually
#: emitted — an action riding on a produced answer, or an acceptance
#: — is caught.)
POLICY_LESS_DISPOSITION_EXCEPTION = "policy-less-disposition"


def _answer_attempt(record: DecisionRecord) -> TierAttempt | None:
    """The attempt that produced the record's answer, if any.

    An attempt produced the answer when it did not abstain, was not
    invalid, was not REJECTED (a rejected answer is a proposal the
    cascade moved past — it can never be the producing attempt of an
    accepted record; PR11 adversarial finding), and its answer equals
    the record's answer.
    """
    for attempt in record.attempts:
        if attempt.abstained or attempt.invalid or attempt.rejected:
            continue
        if attempt.answer is not None and attempt.answer == record.answer:
            return attempt
    return None


def _hard_answer_attempt(record: DecisionRecord) -> TierAttempt | None:
    """The hard terminal attempt that produced the record's answer.

    The HARD_TERMINAL_EXCEPTION is scoped to THIS attempt: a hard flag
    on some other attempt (one that produced a different answer) does
    not exempt a record from the policy-identity invariants (PR11
    adversarial finding).
    """
    for attempt in record.attempts:
        if (
            attempt.hard
            and not attempt.abstained
            and not attempt.invalid
            and attempt.answer is not None
            and attempt.answer == record.answer
        ):
            return attempt
    return None


def _enum_value(value: Any) -> Any:
    """``value`` for an enum member, the value itself otherwise.

    Records built via model_copy can carry raw strings in enum fields;
    the audit must REPORT such records, never crash on them (PR11
    adversarial finding).
    """
    return value.value if isinstance(value, Enum) else value


def _has_valid_answer(record: DecisionRecord) -> bool:
    return any(
        not a.abstained and not a.invalid and a.answer is not None
        for a in record.attempts
    )


def _percentile(sorted_values: list[float], pct: float) -> float:
    """Nearest-rank percentile of an already-sorted list."""
    if not sorted_values:
        return 0.0
    rank = math.ceil(pct / 100.0 * len(sorted_values))
    return sorted_values[max(rank, 1) - 1]


class MetricsReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    spec_id: str
    decisions: int
    accepted: int
    coverage: float  # accepted / decisions
    abstention_rate: float  # records with no valid answer / decisions
    # Records whose action came from fallback. Records do not carry an
    # explicit "came from fallback" flag, so this approximates it as
    # records with answer None and accepted False / decisions.
    fallback_rate: float
    invalid_output_rate: float  # invalid attempts / attempts
    latency_p50_ms: float
    latency_p95_ms: float
    total_cost: float
    cost_per_accepted: float | None  # None when accepted == 0
    per_tier_attempts: dict[str, int]
    per_tier_accepts: dict[str, int]  # tier whose attempt produced the accepted answer
    # Among accepted records that have an outcome, the share whose outcome
    # label differs from the record answer. None when there are no labeled
    # accepted records.
    selective_risk: float | None
    labeled: int  # records with at least one outcome
    unlabeled: int


def compute_metrics(
    spec_id: str,
    records: list[DecisionRecord],
    outcomes: list[Outcome],
) -> MetricsReport:
    decisions = len(records)
    accepted_records = [r for r in records if r.accepted]
    accepted = len(accepted_records)

    attempts = [a for r in records for a in r.attempts]
    invalid_attempts = sum(1 for a in attempts if a.invalid)

    per_tier_attempts: dict[str, int] = {}
    for a in attempts:
        per_tier_attempts[a.tier] = per_tier_attempts.get(a.tier, 0) + 1

    per_tier_accepts: dict[str, int] = {}
    for r in accepted_records:
        attempt = _answer_attempt(r)
        if attempt is not None:
            per_tier_accepts[attempt.tier] = per_tier_accepts.get(attempt.tier, 0) + 1

    latencies = sorted(r.total_latency_ms for r in records)
    total_cost = sum(r.total_cost for r in records)

    # First outcome per decision wins; a record is labeled if it has any.
    outcome_by_decision: dict[str, Outcome] = {}
    for outcome in outcomes:
        outcome_by_decision.setdefault(outcome.decision_id, outcome)
    labeled_records = [r for r in records if r.decision_id in outcome_by_decision]
    labeled_accepted = [r for r in labeled_records if r.accepted]
    if labeled_accepted:
        wrong = sum(
            1
            for r in labeled_accepted
            if outcome_by_decision[r.decision_id].label != r.answer
        )
        selective_risk: float | None = wrong / len(labeled_accepted)
    else:
        selective_risk = None

    def rate(numerator: int) -> float:
        return numerator / decisions if decisions else 0.0

    return MetricsReport(
        spec_id=spec_id,
        decisions=decisions,
        accepted=accepted,
        coverage=rate(accepted),
        abstention_rate=rate(sum(1 for r in records if not _has_valid_answer(r))),
        fallback_rate=rate(
            sum(1 for r in records if r.answer is None and not r.accepted)
        ),
        invalid_output_rate=(
            invalid_attempts / len(attempts) if attempts else 0.0
        ),
        latency_p50_ms=_percentile(latencies, 50),
        latency_p95_ms=_percentile(latencies, 95),
        total_cost=total_cost,
        cost_per_accepted=(total_cost / accepted if accepted else None),
        per_tier_attempts=per_tier_attempts,
        per_tier_accepts=per_tier_accepts,
        selective_risk=selective_risk,
        labeled=len(labeled_records),
        unlabeled=decisions - len(labeled_records),
    )


def audit_records(
    records: list[DecisionRecord],
    specs: dict[str, DecisionSpec],
) -> list[str]:
    """Check the formal audit invariants; return violation strings ([] = clean).

    Invariants:
    (a) every record's spec_hash equals its spec's content_hash (spec known);
    (b) every accepted record has a non-abstained, non-invalid attempt whose
        answer equals the record answer;
    (c) every record with action "allow" is accepted and its answer passes
        validate_answer against its spec — sole exception:
        FAIL_OPEN_ALLOW_EXCEPTION (see the constant above);
    (d) record totals are complete: total_latency_ms >= max attempt latency
        and total_cost >= sum of attempt costs (within epsilon);
    (e) decision_ids are unique;
    (f) every record has at least one attempt or an explicit abstain_reason;
    (g) v0.2 A2 (FR-5): a shadow-mode record never carries an action;
    (h) v0.2 A2: an accepted record carries a policy identity
        (policy_hash), unless the accepting attempt was a hard terminal
        answer — HARD_TERMINAL_EXCEPTION (see the constant above);
    (i) v0.2 A2 (tightened after Grok's A2 audit): a record carrying an
        ALLOW or BLOCK action carries a policy identity (policy_hash),
        in any mode — the api-runner shape (active allow, no policy)
        escapes (h) when accepted=False, so the action itself is
        gated. Exceptions: FAIL_OPEN_ALLOW_EXCEPTION,
        HARD_TERMINAL_EXCEPTION, and POLICY_LESS_DISPOSITION_EXCEPTION
        (see the constants above).
    """
    violations: list[str] = []

    seen: dict[str, int] = {}
    for r in records:
        seen[r.decision_id] = seen.get(r.decision_id, 0) + 1
    for decision_id, count in seen.items():
        if count > 1:
            violations.append(
                f"duplicate decision_id {decision_id!r}: appears {count} times"
            )

    for r in records:
        spec = specs.get(r.spec_id)

        if spec is not None and r.spec_hash != spec.content_hash():
            violations.append(
                f"record {r.decision_id}: spec_hash {r.spec_hash!r} does not "
                f"match content_hash of spec {r.spec_id!r}"
            )

        if r.accepted and _answer_attempt(r) is None:
            violations.append(
                f"record {r.decision_id}: accepted but no non-abstained, "
                f"non-invalid attempt produced answer {r.answer!r}"
            )

        if r.action == Action.ALLOW:
            if not r.accepted:
                fail_open_exception = (
                    r.answer is None
                    and spec is not None
                    and spec.fallback == Fallback.FAIL_OPEN
                )
                if not fail_open_exception:
                    violations.append(
                        f"record {r.decision_id}: action is 'allow' but the "
                        f"record is not accepted (and the "
                        f"{FAIL_OPEN_ALLOW_EXCEPTION} exception does not "
                        f"apply)"
                    )
            elif spec is not None:
                try:
                    validate_answer(spec, r.answer)
                except InvalidAnswer as exc:
                    violations.append(
                        f"record {r.decision_id}: action is 'allow' but "
                        f"answer fails validation: {exc}"
                    )

        if r.mode == Mode.SHADOW and r.action is not None:
            violations.append(
                f"record {r.decision_id}: shadow-mode record carries "
                f"action {_enum_value(r.action)!r}; shadow never acts (FR-5)"
            )

        if (
            r.accepted
            and r.policy_hash is None
            and _hard_answer_attempt(r) is None
        ):
            violations.append(
                f"record {r.decision_id}: accepted but policy_hash is "
                f"None and no attempt is a hard terminal answer "
                f"(acceptance without policy identity; exception: "
                f"{HARD_TERMINAL_EXCEPTION})"
            )

        # The answerless half of the policy-less disposition is scoped
        # to the spec's OWN fallback: a policy-less BLOCK is the
        # disposition only of a fail_closed spec — on a defer spec a
        # policy-less cascade with no proposal yields ASK, never
        # BLOCK (PR11 adversarial finding).
        fallback_action = (
            {
                Fallback.DEFER: Action.ASK,
                Fallback.FAIL_CLOSED: Action.BLOCK,
                Fallback.FAIL_OPEN: Action.ALLOW,
            }.get(spec.fallback)
            if spec is not None
            else None
        )
        policy_less_disposition = (
            r.policy_id is None
            and r.policy_version is None
            and not r.accepted
            and (
                r.action == Action.ASK
                or (
                    r.answer is None
                    and fallback_action is not None
                    and r.action == fallback_action
                )
            )
        )
        if (
            r.action in (Action.ALLOW, Action.BLOCK)
            and r.policy_hash is None
            and _hard_answer_attempt(r) is None
            and not policy_less_disposition
            and not (
                r.action == Action.ALLOW
                and r.answer is None
                and spec is not None
                and spec.fallback == Fallback.FAIL_OPEN
            )
        ):
            violations.append(
                f"record {r.decision_id}: action is {_enum_value(r.action)!r} "
                f"but policy_hash is None and no named exception "
                f"applies ({FAIL_OPEN_ALLOW_EXCEPTION} / "
                f"{HARD_TERMINAL_EXCEPTION} / "
                f"{POLICY_LESS_DISPOSITION_EXCEPTION})"
            )

        if r.attempts:
            max_latency = max(a.latency_ms for a in r.attempts)
            if r.total_latency_ms < max_latency - _EPS:
                violations.append(
                    f"record {r.decision_id}: total_latency_ms "
                    f"{r.total_latency_ms} is less than max attempt latency "
                    f"{max_latency}"
                )
            attempt_cost = sum(a.cost_estimate for a in r.attempts)
            if r.total_cost < attempt_cost - _EPS:
                violations.append(
                    f"record {r.decision_id}: total_cost {r.total_cost} is "
                    f"less than sum of attempt costs {attempt_cost}"
                )

        if not r.attempts and not r.abstain_reason:
            violations.append(
                f"record {r.decision_id}: no attempts and no abstain_reason "
                f"(empty trace)"
            )

    return violations


class AuditLog:
    """Append-only JSON-lines writer for categorical decision metadata.

    Each line carries only {decision_id, spec_id, action, accepted,
    tier_of_answer, timestamp}. Raw state and answers are never written
    (telemetry boundary, design doc S5).

    v0.2 A2: ``path`` may be None, giving an in-memory log (the lines
    accumulate in ``entries`` and nothing is written to disk) — the
    mode the API service and the CLI use when they wire one AuditLog
    into their production cascades. With a path, behavior is exactly
    the v0.1 file writer, and lines accumulate in ``entries`` too.

    When ``max_entries`` is not None, ``entries`` is a bounded
    ``collections.deque(maxlen=max_entries)`` rather than a ``list``
    (so callers should iterate or convert with ``list(log.entries)``
    instead of slicing).
    """

    def __init__(
        self, path: str | Path | None = None, max_entries: int | None = None
    ) -> None:
        if max_entries is not None and max_entries < 0:
            raise ValueError("max_entries must be >= 0")
        self.path = Path(path) if path is not None else None
        self.max_entries = max_entries
        self.entries: list[dict[str, Any]] | deque[dict[str, Any]] = (
            deque(maxlen=max_entries) if max_entries is not None else []
        )
        self._fh: TextIO | None = None
        self._finalizer: weakref.finalize | None = None

    @staticmethod
    def _close_handle(fh: TextIO) -> None:
        try:
            if not fh.closed:
                fh.close()
        except OSError:
            pass

    def close(self) -> None:
        if self._finalizer is not None:
            self._finalizer.detach()
            self._finalizer = None
        if self._fh is not None:
            self._close_handle(self._fh)
            self._fh = None

    def __enter__(self) -> "AuditLog":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()

    def emit(self, record: DecisionRecord) -> None:
        attempt = _answer_attempt(record)
        line = {
            "decision_id": record.decision_id,
            "spec_id": record.spec_id,
            "action": _enum_value(record.action) if record.action is not None else None,
            "accepted": record.accepted,
            # v0.2 A2 (Grok A2 audit): mode and policy identity are
            # categorical metadata, inside the telemetry boundary —
            # the audit trail must show them.
            "mode": _enum_value(record.mode) if record.mode is not None else None,
            "policy_hash": record.policy_hash,
            "tier_of_answer": attempt.tier if attempt is not None else None,
            "timestamp": record.timestamp,
        }
        self.entries.append(line)
        if self.path is None:
            return
        if self._fh is None or self._fh.closed:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._fh = self.path.open("a", encoding="utf-8")
            self._finalizer = weakref.finalize(self, self._close_handle, self._fh)
        self._fh.write(json.dumps(line, sort_keys=True) + "\n")
        self._fh.flush()

    @classmethod
    def read(cls, path: str | Path) -> list[dict[str, Any]]:
        p = Path(path)
        if not p.exists():
            return []
        return [
            json.loads(line)
            for line in p.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
