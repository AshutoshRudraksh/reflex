"""Calibration, drift monitoring, and policy registry (PR5).

Self-contained outputs: calibration produces plain Policy-shaped dicts
(see :mod:`reflex.calibration.fit`) so integration with
``reflex.core.policy.Policy`` (parallel PR) is a trivial construction.
"""

from reflex.calibration.drift import DriftReport, detect_drift, population_stability_index
from reflex.calibration.fit import (
    ACCEPT_NOTHING_THRESHOLD,
    CurvePoint,
    FitResult,
    LabeledExample,
    calibration_metrics,
    clopper_pearson_upper,
    fit_policy,
    min_support_for,
    risk_coverage_curve,
)
from reflex.calibration.registry import PolicyRegistry

__all__ = [
    "ACCEPT_NOTHING_THRESHOLD",
    "CurvePoint",
    "DriftReport",
    "FitResult",
    "LabeledExample",
    "PolicyRegistry",
    "calibration_metrics",
    "clopper_pearson_upper",
    "detect_drift",
    "fit_policy",
    "min_support_for",
    "population_stability_index",
    "risk_coverage_curve",
]
