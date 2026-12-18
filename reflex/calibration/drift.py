"""Drift monitoring (design doc S3 monitor).

Pure-Python Population Stability Index (PSI) over equal-width bins on
[0, 1], with epsilon smoothing so empty bins never produce inf/nan.
"""

from __future__ import annotations

import math

from pydantic import BaseModel, ConfigDict

_EPS = 1e-4


class DriftReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    psi: float
    coverage_delta: float
    drifted: bool
    reference_n: int
    current_n: int


def _proportions(values: list[float], bins: int) -> list[float]:
    counts = [0] * bins
    for v in values:
        clamped = min(max(v, 0.0), 1.0)
        idx = int(clamped * bins)
        if idx >= bins:
            idx = bins - 1
        counts[idx] += 1
    n = len(values)
    if n == 0:
        return [1.0 / bins] * bins
    # Epsilon smoothing: add eps to every bin, renormalise.
    smoothed = [(c / n) + _EPS for c in counts]
    total = sum(smoothed)
    return [s / total for s in smoothed]


def population_stability_index(
    reference: list[float], current: list[float], bins: int = 10
) -> float:
    """PSI between two score samples over equal-width bins on [0, 1]."""
    if bins <= 0:
        raise ValueError("bins must be positive")
    ref_props = _proportions(reference, bins)
    cur_props = _proportions(current, bins)
    psi = 0.0
    for r, c in zip(ref_props, cur_props):
        psi += (c - r) * math.log(c / r)
    return float(psi)


def detect_drift(
    reference_scores: list[float],
    current_scores: list[float],
    reference_coverage: float,
    current_coverage: float,
    psi_threshold: float = 0.2,
    coverage_threshold: float = 0.1,
) -> DriftReport:
    psi = population_stability_index(reference_scores, current_scores)
    coverage_delta = float(current_coverage - reference_coverage)
    drifted = bool(psi > psi_threshold or abs(coverage_delta) > coverage_threshold)
    return DriftReport(
        psi=psi,
        coverage_delta=coverage_delta,
        drifted=drifted,
        reference_n=len(reference_scores),
        current_n=len(current_scores),
    )
