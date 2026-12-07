"""Shared scorer types: results, response metadata and dotted-path lookup."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ScoreResult(BaseModel):
    """One scorer's verdict on one output. ``score`` is in [0, 1]."""

    model_config = ConfigDict(frozen=True)

    score: float = Field(ge=0.0, le=1.0)
    passed: bool
    detail: str = ""


@dataclass(frozen=True)
class ResponseMeta:
    """Facts about the call that produced the output, used by latency and cost scorers."""

    latency_ms: float | None = None
    cost_usd: float | None = None


class _Missing:
    def __repr__(self) -> str:
        return "MISSING"


MISSING: Any = _Missing()


def get_path(value: Any, path: str | None) -> Any:
    """Look up a dotted path such as ``items.0.name``. Returns ``MISSING`` when absent."""
    if path is None or path in ("", "$"):
        return value
    current = value
    for part in path.removeprefix("$.").split("."):
        if isinstance(current, dict):
            if part not in current:
                return MISSING
            current = current[part]
        elif isinstance(current, list):
            if not part.lstrip("-").isdigit():
                return MISSING
            index = int(part)
            if not -len(current) <= index < len(current):
                return MISSING
            current = current[index]
        else:
            return MISSING
    return current


def values_equal(
    actual: Any, expected: Any, tolerance: float | None = None, rel_tolerance: float | None = None
) -> bool:
    """Equality with optional absolute/relative tolerance for numbers."""
    is_num = (
        isinstance(actual, int | float)
        and isinstance(expected, int | float)
        and not isinstance(actual, bool)
        and not isinstance(expected, bool)
    )
    if is_num:
        if math.isnan(actual) or math.isnan(expected):
            return False
        allowed = 0.0
        if tolerance is not None:
            allowed = max(allowed, tolerance)
        if rel_tolerance is not None:
            allowed = max(allowed, abs(expected) * rel_tolerance)
        return bool(abs(actual - expected) <= allowed + 1e-12)
    return bool(actual == expected)
