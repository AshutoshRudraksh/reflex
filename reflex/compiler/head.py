"""Compilation: train a local head from labeled records (design doc S3/S4).

The v0.1 head is a deterministic token log-odds scorer (naive-Bayes style)
over state fields — no third-party ML dependency, fully reproducible.
Teacher data must be licensed for this use; this module trains only on
records the caller supplies (design doc S4 compilation gate).
"""

from __future__ import annotations

import math
import re
import time
from typing import Any

from pydantic import BaseModel, ConfigDict, PrivateAttr

from reflex.core.backend import BackendResult
from reflex.core.hashing import content_hash
from reflex.core.spec import DecisionSpec

_WORD = re.compile(r"[a-z0-9]+")


def featurize(state: dict[str, Any]) -> set[str]:
    """Tokens: 'field=value' for scalars, words for text fields."""
    tokens: set[str] = set()
    for field, value in state.items():
        if isinstance(value, bool) or value is None:
            tokens.add(f"{field}={value}")
        elif isinstance(value, (int, float)):
            tokens.add(f"{field}={value}")
        elif isinstance(value, str):
            tokens.add(f"{field}={value.lower()}")
            for w in _WORD.findall(value.lower()):
                tokens.add(f"{field}:{w}")
        elif isinstance(value, (list, tuple)):
            for item in value:
                if isinstance(item, str):
                    tokens.add(f"{field}={item.lower()}")
    return tokens


def _canonical(value: Any) -> Any:
    """Canonical form for example identity: exact and type-aware.

    Numbers unify the way Python equality unifies them (as dict
    values, 1 == 1.0 == True), strings keep their case, and nested
    structures are preserved. Identity must NOT inherit featurize's
    lossy feature extraction (lowercasing, dropped dict-valued
    fields): the PR10 adversarial pass showed the featurized identity
    both split equal examples (1 vs 1.0 vs True) and merged distinct
    ones (states differing only in a dict payload or in case).
    """
    if isinstance(value, bool):
        return float(int(value))
    if isinstance(value, int):
        return float(value) if abs(value) < 2**53 else value
    if isinstance(value, float):
        return value
    if isinstance(value, dict):
        return {str(k): _canonical(value[k]) for k in sorted(value, key=str)}
    if isinstance(value, (list, tuple)):
        return [_canonical(v) for v in value]
    return value


def example_hash(state: dict[str, Any], label: bool) -> str:
    """Canonical per-example hash, shared by training and certification.

    Two examples are the same example iff their canonicalized state
    and label agree; this is the identity the promotion gate uses to
    detect certification-on-training leakage (v0.2, Grok gate catch
    A1.3; identity hardened after the PR10 adversarial pass).
    """
    return content_hash({"state": _canonical(state), "label": _canonical(label)})


class LocalHead(BaseModel):
    model_config = ConfigDict(frozen=True)

    version: str = "1.0.0"
    weights: dict[str, float]
    bias: float
    trained_on: int
    fit_set_hash: str
    # Per-example hashes of the training set, so the promotion gate can
    # prove a certification set is disjoint from training data instead
    # of trusting the caller. Empty only for heads constructed by hand
    # (not via train_head); the gate treats that as unverifiable and
    # refuses to certify (see gate.py).
    training_hashes: list[str] = []
    # Commitment over training_hashes, set by train_head: the gate
    # recomputes it and refuses heads whose hash list does not match
    # its own commitment (an inconsistent or edited list is
    # unverifiable). A fully forged, self-consistent head remains
    # outside the in-process trust boundary — see gate.py.
    training_hash_commitment: str | None = None

    def score(self, state: dict[str, Any]) -> float:
        z = self.bias + sum(self.weights.get(t, 0.0) for t in featurize(state))
        return 1.0 / (1.0 + math.exp(-z))

    _content_hash_cache: str | None = PrivateAttr(default=None)

    def content_hash(self) -> str:
        cached = self._content_hash_cache
        if cached is None:
            cached = content_hash(self.model_dump(mode="json"))
            self._content_hash_cache = cached
        return cached

    def model_copy(
        self, *, update: dict[str, Any] | None = None, deep: bool = False
    ) -> "LocalHead":
        copied = super().model_copy(update=update, deep=deep)
        if update:
            copied._content_hash_cache = None
        return copied


def train_head(examples: list[tuple[dict[str, Any], bool]], version: str = "1.0.0") -> LocalHead:
    """Fit token log-odds with Laplace smoothing. Deterministic."""
    pos_counts: dict[str, int] = {}
    neg_counts: dict[str, int] = {}
    n_pos = n_neg = 0
    for state, positive in examples:
        counts = pos_counts if positive else neg_counts
        if positive:
            n_pos += 1
        else:
            n_neg += 1
        for t in featurize(state):
            counts[t] = counts.get(t, 0) + 1
    if n_pos == 0 or n_neg == 0:
        raise ValueError("training requires both positive and negative examples")
    vocab = set(pos_counts) | set(neg_counts)
    weights = {}
    for t in vocab:
        p = (pos_counts.get(t, 0) + 1) / (n_pos + 2)
        q = (neg_counts.get(t, 0) + 1) / (n_neg + 2)
        weights[t] = math.log(p / q)
    bias = math.log((n_pos + 1) / (n_neg + 1))
    fit_hash = content_hash(sorted((sorted(featurize(s)), y) for s, y in examples))
    hashes = sorted({example_hash(s, y) for s, y in examples})
    return LocalHead(version=version, weights=weights, bias=bias,
                     trained_on=len(examples), fit_set_hash=fit_hash,
                     training_hashes=hashes,
                     training_hash_commitment=content_hash(hashes))


class LocalHeadBackend:
    """The compiled head exposed through the standard Backend contract."""

    name = "local-head"
    tier = "local"

    def __init__(self, head: LocalHead):
        self._head = head
        self.version = head.version

    def decide(self, spec: DecisionSpec, state: dict[str, Any], deadline_ms: int) -> BackendResult:
        start = time.perf_counter()
        s = self._head.score(state)
        return BackendResult(
            backend_name=self.name, backend_version=self.version,
            answer=s, score=s,
            latency_ms=(time.perf_counter() - start) * 1000.0,
            cost_estimate=0.0,
            metadata={"head_hash": self._head.content_hash()},
        )
