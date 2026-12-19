"""Answer validation at the decision boundary (FR-2, design doc S3 step 4).

Model output proposes; validation disposes. An answer that fails its spec
is never accepted, whatever its score.
"""

from __future__ import annotations

from typing import Any

from reflex.core.spec import DecisionSpec, DecisionType


class InvalidAnswer(ValueError):
    pass


def validate_answer(spec: DecisionSpec, answer: Any) -> None:
    """Raise InvalidAnswer unless ``answer`` conforms to ``spec``."""
    if spec.type == DecisionType.CHOICE:
        if answer not in (spec.options or []):
            raise InvalidAnswer(f"choice answer {answer!r} not in options {spec.options!r}")
    elif spec.type == DecisionType.SCORE:
        if isinstance(answer, bool) or not isinstance(answer, (int, float)):
            raise InvalidAnswer(f"score answer {answer!r} is not numeric")
        lo, hi = spec.range  # type: ignore[misc]
        if not (lo <= float(answer) <= hi):
            raise InvalidAnswer(f"score answer {answer!r} outside range {spec.range!r}")
    elif spec.type == DecisionType.BOOLEAN:
        if not isinstance(answer, bool):
            raise InvalidAnswer(f"boolean answer {answer!r} is not a bool")
