"""Run the job-watcher MVP end to end (design doc S8).

Usage:  python examples/job-watcher/run.py [--out /tmp/records.jsonl]

Loads the synthetic postings, evaluates them in SHADOW mode through the
rules + local tiers, prints the full ranked review list (shadow mode never
suppresses a posting), then joins outcomes and prints coverage and
selective risk at the 0.6 accept threshold. Output is deterministic
except for latency figures.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # repo root, for `reflex`

from evaluate import evaluate_all  # noqa: E402
from reflex.observability import AuditLog, audit_records  # noqa: E402

HERE = Path(__file__).resolve().parent
ACCEPT_THRESHOLD = 0.6
POSITIVE_OUTCOMES = {"saved", "applied", "interview"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--out",
        default=str(Path(tempfile.gettempdir()) / "job-watcher-records.jsonl"),
        help="where to write DecisionRecords as JSONL (default: tempfile dir)",
    )
    args = parser.parse_args()

    postings = json.loads((HERE / "data" / "postings.json").read_text(encoding="utf-8"))
    outcomes = json.loads((HERE / "data" / "outcomes.json").read_text(encoding="utf-8"))
    outcome_by_id = {o["posting_id"]: o["outcome"] for o in outcomes}

    audit_log = AuditLog()
    spec, records = evaluate_all(postings, audit_log=audit_log)  # SHADOW mode
    violations = audit_records(records, {spec.id: spec})
    by_posting = {p["id"]: p for p in postings}
    record_by_decision = {r.decision_id: r for r in records}

    print(f"job-watcher review list (mode={spec.mode.value}, spec={spec.id} v{spec.version})")
    ranked = sorted(
        records,
        key=lambda r: (-(r.answer if isinstance(r.answer, (int, float)) else -1.0), r.decision_id),
    )
    for r in ranked:
        posting_id = r.decision_id.removeprefix("decision-")
        p = by_posting[posting_id]
        score = f"{r.answer:.2f}" if isinstance(r.answer, (int, float)) else "  - "
        print(f"{score}  {posting_id}  {p['title']} @ {p['company']} ({p['location']})")

    labeled = 0
    unlabeled = 0
    accepted_labeled = 0
    accepted_errors = 0
    for r in records:
        posting_id = r.decision_id.removeprefix("decision-")
        outcome = outcome_by_id.get(posting_id)
        if outcome is None:
            unlabeled += 1
            continue
        labeled += 1
        accepted = isinstance(r.answer, (int, float)) and r.answer >= ACCEPT_THRESHOLD
        if accepted:
            accepted_labeled += 1
            if outcome not in POSITIVE_OUTCOMES:
                accepted_errors += 1

    coverage = accepted_labeled / labeled if labeled else 0.0
    selective_risk = accepted_errors / accepted_labeled if accepted_labeled else 0.0
    mean_latency = sum(r.total_latency_ms for r in records) / len(records) if records else 0.0
    total_cost = sum(r.total_cost for r in records)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fh:
        for r in records:
            fh.write(r.model_dump_json() + "\n")

    print("report")
    print(f"decisions: {len(records)}")
    print(f"labeled: {labeled}")
    print(f"unlabeled: {unlabeled}")
    print(f"accepted (labeled, threshold {ACCEPT_THRESHOLD}): {accepted_labeled}")
    print(f"coverage: {coverage:.4f}")
    print(f"selective risk: {selective_risk:.4f}")
    print(f"mean latency ms: {mean_latency:.3f}")
    print(f"total cost: {total_cost:.2f}")
    print(f"audit violations: {len(violations)}")
    for violation in violations:
        print(f"  {violation}")
    print(f"records written: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
