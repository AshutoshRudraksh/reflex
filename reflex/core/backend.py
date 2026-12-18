"""The Backend protocol: the durable adapter contract (design doc S3, S5).

Backends propose answers. Policy (reflex.core.policy) decides whether an
answer may be used. The two responsibilities never merge.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, model_validator

from reflex.core.spec import DecisionSpec


class BackendResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    backend_name: str
    backend_version: str
    answer: Any = None
    score: float | None = None  # confidence in [0, 1] when the backend scores
    abstained: bool = False
    abstain_reason: str | None = None
    latency_ms: float = 0.0
    cost_estimate: float = 0.0  # USD estimate for this attempt
    metadata: dict[str, Any] = {}

    @model_validator(mode="after")
    def _check(self) -> "BackendResult":
        if not self.abstained and self.answer is None:
            raise ValueError("a non-abstaining result must carry an answer")
        if self.abstained and self.abstain_reason is None:
            raise ValueError("an abstention must carry a reason")
        if self.score is not None and not (0.0 <= self.score <= 1.0):
            raise ValueError("score must be within [0, 1]")
        return self


@runtime_checkable
class Backend(Protocol):
    """Synchronous adapter contract for v0.1 (design doc shows the async
    shape; the seam, not the concurrency model, is the durable asset)."""

    name: str
    version: str
    tier: str

    def decide(
        self, spec: DecisionSpec, state: dict[str, Any], deadline_ms: int
    ) -> BackendResult:
        ...
