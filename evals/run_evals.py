"""Run the frozen eval protocol (design doc S7): hash the protocol files,
run the suite 3 times, assert identical outcomes, write results/latest.json.

Usage: python evals/run_evals.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from reflex.eval.harness import load_suite, protocol_hash, run_suite  # noqa: E402

RUNS = 3


def main() -> int:
    evals_dir = Path(__file__).resolve().parent
    phash = protocol_hash(evals_dir)
    suite = load_suite(evals_dir)

    reports = [run_suite(suite) for _ in range(RUNS)]
    first = [r.model_dump(mode="json") for r in reports[0].results]
    for i, report in enumerate(reports[1:], start=2):
        assert [r.model_dump(mode="json") for r in report.results] == first, (
            f"run {i} outcomes differ from run 1: suite is not deterministic"
        )
    report = reports[0]

    latest = {
        "protocol_hash": phash,
        "runs": RUNS,
        "agreement_rate": report.agreement_rate,
        "per_spec": report.per_spec,
        "per_subgroup": report.per_subgroup,
        "selective": {
            "spec": "job.relevance",
            "total": report.selective.total,
            "allows": report.selective.allows,
            "coverage": report.selective.coverage,
            "selective_risk": report.selective.selective_risk,
        },
        "scenarios_total": report.total,
        "scenarios_passed": report.passed,
    }
    out = evals_dir / "results" / "latest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(latest, indent=2) + "\n")

    print(f"protocol_hash: {phash}")
    print(f"runs: {RUNS} (all outcomes identical)")
    print(f"scenarios: {report.passed}/{report.total} passed")
    print(f"agreement_rate: {report.agreement_rate:.4f}")
    print(f"per_spec: {json.dumps(report.per_spec, sort_keys=True)}")
    print(f"per_subgroup: {json.dumps(report.per_subgroup, sort_keys=True)}")
    print(
        "selective[job.relevance]: "
        f"coverage={report.selective.coverage:.4f} "
        f"selective_risk={report.selective.selective_risk:.4f} "
        f"allows={report.selective.allows}/{report.selective.total}"
    )
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
