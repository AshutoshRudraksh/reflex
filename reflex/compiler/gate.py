"""The compilation promotion gate (design doc S4).

A local head may be promoted only when, on a FROZEN evaluation set, it
matches the labels at the required agreement, its selective risk at the
operating threshold stays within the risk target, and it has a
rollback-ready predecessor (checked by the caller via the registry).

Certification hygiene (v0.2, Grok gate catch A1.3): the gate must never
certify a head on its own training data. v0.1's gate took the caller's
word for what the frozen set was, and the PR5B usage in fact passed the
head's own 21 training examples as the frozen set (research lane 7:
leave-one-out on the same examples collapses agreement to 8/21). The
gate now verifies disjointness itself, from the per-example training
hashes the head carries: any frozen example whose hash appears in the
head's training hashes fails the gate, a head that carries no training
hashes is unverifiable and also fails, and a head whose hash list does
not match its own training-hash commitment (set by train_head) is
likewise unverifiable. Trust boundary, stated plainly: the gate
protects against accidental leakage and inconsistent hash lists for
heads produced in-process; a deliberately forged, self-consistent
head object is outside this threat model. Use
:func:`split_train_calibrate_certify` to build the three disjoint
splits (train / calibrate / certify) from one labeled pool.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from reflex.compiler.head import LocalHead, example_hash
from reflex.core.hashing import content_hash


class GateReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    passed: bool
    agreement: float
    coverage: float
    selective_risk: float
    support: int
    reasons: list[str]
    # Number of certification examples found in the head's training set;
    # None when the head carries no training hashes (unverifiable).
    training_overlap: int | None = None


def split_train_calibrate_certify(
    examples: list[tuple[dict[str, Any], bool]],
    seed: str = "reflex-certify-v1",
    calibrate_fraction: float = 0.25,
    certify_fraction: float = 0.25,
) -> tuple[
    list[tuple[dict[str, Any], bool]],
    list[tuple[dict[str, Any], bool]],
    list[tuple[dict[str, Any], bool]],
]:
    """Deterministically split a labeled pool into disjoint splits.

    Assignment is by a seeded hash of the canonical example, so the
    split is stable across runs and independent of input order. The
    three returned lists are disjoint by construction and together
    cover the input (duplicate examples in the input stay duplicates
    within exactly one split).
    """
    if not 0.0 <= calibrate_fraction < 1.0 or not 0.0 <= certify_fraction < 1.0:
        raise ValueError("split fractions must lie in [0, 1)")
    if calibrate_fraction + certify_fraction >= 1.0:
        raise ValueError("calibrate + certify fractions must leave a training split")
    train: list[tuple[dict[str, Any], bool]] = []
    calibrate: list[tuple[dict[str, Any], bool]] = []
    certify: list[tuple[dict[str, Any], bool]] = []
    for state, label in examples:
        bucket = int(content_hash([seed, example_hash(state, label)])[:8], 16) % 1000
        cut_cal = round(calibrate_fraction * 1000)
        cut_cert = cut_cal + round(certify_fraction * 1000)
        if bucket < cut_cal:
            calibrate.append((state, label))
        elif bucket < cut_cert:
            certify.append((state, label))
        else:
            train.append((state, label))
    return train, calibrate, certify


def promotion_gate(
    head: LocalHead,
    frozen: list[tuple[dict[str, Any], bool]],
    threshold: float,
    risk_target: float,
    min_agreement: float = 0.9,
) -> GateReport:
    if not frozen:
        raise ValueError("promotion gate requires a non-empty frozen set")
    reasons: list[str] = []

    # Certification hygiene: the frozen set must be disjoint from the
    # head's training examples, verified from the head's own hashes.
    training_hashes = set(head.training_hashes)
    if not training_hashes:
        training_overlap: int | None = None
        reasons.append(
            "head carries no training hashes; certification disjointness "
            "cannot be verified, so the gate cannot certify this head"
        )
    elif (
        head.training_hash_commitment is None
        or content_hash(sorted(head.training_hashes)) != head.training_hash_commitment
    ):
        training_overlap = None
        reasons.append(
            "head's training hashes do not match its training-hash "
            "commitment; the hash list is inconsistent or was edited, "
            "so disjointness cannot be verified"
        )
    else:
        training_overlap = sum(
            1 for state, label in frozen if example_hash(state, label) in training_hashes
        )
        if training_overlap:
            reasons.append(
                f"certification set intersects the training set on "
                f"{training_overlap} example(s); the gate never certifies "
                f"on training data"
            )

    agree = accepted = errors = 0
    for state, positive in frozen:
        s = head.score(state)
        if (s >= 0.5) == positive:
            agree += 1
        if s >= threshold:
            accepted += 1
            if not positive:
                errors += 1
    agreement = agree / len(frozen)
    coverage = accepted / len(frozen)
    risk = errors / accepted if accepted else 0.0
    if agreement < min_agreement:
        reasons.append(f"agreement {agreement:.3f} < required {min_agreement}")
    if risk > risk_target:
        reasons.append(f"selective risk {risk:.3f} > risk target {risk_target}")
    if accepted == 0:
        reasons.append("head accepts nothing at the operating threshold")
    return GateReport(passed=not reasons, agreement=agreement, coverage=coverage,
                      selective_risk=risk, support=len(frozen), reasons=reasons,
                      training_overlap=training_overlap)
