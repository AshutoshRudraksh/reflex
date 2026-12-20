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
import weakref
from typing import Any

from pydantic import BaseModel, ConfigDict

from reflex.core.backend import BackendResult
from reflex.core.hashing import content_hash
from reflex.core.spec import DecisionSpec

_WORD = re.compile(r"[a-z0-9]+")
# Assumes frozen LocalHead inner containers (e.g. weights, training_hashes) are not mutated in place.
_HEAD_HASH_CACHE: dict[int, str] = {}


def _numeric_bucket(value: int | float) -> str:
    """Coarse log-scale bucket so continuous numeric features generalize."""
    if math.isnan(value) or math.isinf(value):
        return "nonfinite"
    if value == 0:
        return "0"
    sign = "pos" if value > 0 else "neg"
    # Half-decade log10 buckets (~3.16x width)
    bucket = math.floor(2.0 * math.log10(abs(float(value))))
    return f"{sign}:{bucket}"


def _sigmoid(z: float) -> float:
    if z >= 0.0:
        if z > 500.0:
            return 1.0
        return 1.0 / (1.0 + math.exp(-z))
    if z < -500.0:
        return 0.0
    ez = math.exp(z)
    return ez / (1.0 + ez)


def _fit_temperature(loo_logits: list[float], labels: list[bool]) -> float:
    """Deterministic golden-section search for T >= 1.0 minimizing LOO NLL."""
    if not loo_logits:
        return 1.0

    def nll(log_t: float) -> float:
        t = math.exp(log_t)
        total = 0.0
        for z, y in zip(loo_logits, labels):
            s = z / t
            # log(1 + exp(s)) - y*s, overflow-safe
            if s > 0.0:
                log1p_exp = s + math.log1p(math.exp(-s))
            else:
                log1p_exp = math.log1p(math.exp(s))
            total += log1p_exp - (s if y else 0.0)
        return total

    lo, hi = 0.0, 3.0  # T in [1.0, ~20.09]
    inv_phi = (math.sqrt(5.0) - 1.0) / 2.0
    c = hi - inv_phi * (hi - lo)
    d = lo + inv_phi * (hi - lo)
    fc, fd = nll(c), nll(d)
    for _ in range(40):
        if fc < fd:
            hi, d, fd = d, c, fc
            c = hi - inv_phi * (hi - lo)
            fc = nll(c)
        else:
            lo, c, fc = c, d, fd
            d = lo + inv_phi * (hi - lo)
            fd = nll(d)
    best_log_t = 0.5 * (lo + hi)
    if nll(0.0) <= nll(best_log_t):
        return 1.0
    return math.exp(best_log_t)


def featurize(state: dict[str, Any]) -> set[str]:
    """Tokens: 'field=value' for scalars, log-scale buckets for numbers, words for text."""
    tokens: set[str] = set()
    for field, value in state.items():
        if isinstance(value, bool) or value is None:
            tokens.add(f"{field}={value}")
        elif isinstance(value, (int, float)):
            tokens.add(f"{field}={value}")
            tokens.add(f"{field}:num={_numeric_bucket(value)}")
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
    temperature: float = 1.0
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
        t = self.temperature if self.temperature > 0.0 else 1.0
        z = (self.bias + sum(self.weights.get(tok, 0.0) for tok in featurize(state))) / t
        return _sigmoid(z)

    def content_hash(self) -> str:
        key = id(self)
        cached = _HEAD_HASH_CACHE.get(key)
        if cached is None:
            cached = content_hash(self.model_dump(mode="json"))
            _HEAD_HASH_CACHE[key] = cached
            weakref.finalize(self, _HEAD_HASH_CACHE.pop, key, None)
        return cached


def train_head(
    examples: list[tuple[dict[str, Any], bool]],
    version: str = "1.0.0",
    *,
    calibrate_temperature: bool = True,
) -> LocalHead:
    """Fit token log-odds with Laplace smoothing + LOO temperature scaling. Deterministic."""
    pos_counts: dict[str, int] = {}
    neg_counts: dict[str, int] = {}
    n_pos = n_neg = 0
    featurized: list[tuple[set[str], bool]] = []
    for state, positive in examples:
        toks = featurize(state)
        featurized.append((toks, positive))
        counts = pos_counts if positive else neg_counts
        if positive:
            n_pos += 1
        else:
            n_neg += 1
        for t in toks:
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

    temperature = 1.0
    if calibrate_temperature and n_pos >= 2 and n_neg >= 2:
        loo_logits: list[float] = []
        labels: list[bool] = []
        for toks, y in featurized:
            np_i = n_pos - (1 if y else 0)
            nn_i = n_neg - (0 if y else 1)
            z = math.log((np_i + 1) / (nn_i + 1))
            for t in toks:
                pc = pos_counts.get(t, 0) - (1 if y else 0)
                nc = neg_counts.get(t, 0) - (0 if y else 1)
                if pc > 0 or nc > 0:
                    p_i = (pc + 1) / (np_i + 2)
                    q_i = (nc + 1) / (nn_i + 2)
                    z += math.log(p_i / q_i)
            loo_logits.append(z)
            labels.append(y)
        temperature = _fit_temperature(loo_logits, labels)

    fit_hash = content_hash(sorted((sorted(toks), y) for toks, y in featurized))
    hashes = sorted({example_hash(s, y) for s, y in examples})
    return LocalHead(version=version, weights=weights, bias=bias,
                     temperature=temperature,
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
