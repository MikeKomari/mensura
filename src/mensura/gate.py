"""Gate policy (``gate.yaml``) and the decision rules (TSD "Gate order")."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

Verdict = Literal["PASS", "BLOCKED", "ERROR"]
Severity = Literal["error", "block", "warn"]


class GateError(ValueError):
    """gate.yaml is missing or invalid."""


class RegressionRule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_pct: float = Field(ge=0)
    action: Literal["warn", "block"] = "warn"


class JudgeThresholds(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    min_agreement: float = Field(default=0.80, ge=0, le=1)
    min_kappa: float = Field(default=0.60, ge=-1, le=1)
    min_labels: int = Field(default=50, ge=1)


class GateConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tolerance: float = Field(ge=0, description="How much worse (on the 0-1 metric) is acceptable.")
    confidence: float = Field(default=0.95, gt=0.5, lt=1)
    bootstrap_resamples: int = Field(default=10_000, ge=1_000, le=200_000)
    bootstrap_method: Literal["percentile", "bca", "basic"] = "percentile"
    seed: int = 1234
    critical_policy: Literal["all", "majority"] = "all"
    max_error_rate: float = Field(default=0.0, ge=0, le=1)
    cost_regression: RegressionRule = RegressionRule(max_pct=20, action="warn")
    latency_p95_regression: RegressionRule = RegressionRule(max_pct=25, action="warn")
    judge: JudgeThresholds = JudgeThresholds()
    budget_usd_per_run: float | None = Field(default=None, gt=0)


def load_gate(path: str | Path) -> GateConfig:
    file = Path(path)
    if not file.is_file():
        raise GateError(f"{file}: not found (the gate needs an explicit tolerance)")
    try:
        return GateConfig.model_validate(yaml.safe_load(file.read_text(encoding="utf-8")))
    except yaml.YAMLError as exc:
        raise GateError(f"{file}: invalid YAML: {exc}") from exc
    except ValidationError as exc:
        msgs = "; ".join(f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors())
        raise GateError(f"{file}: {msgs}") from exc


class Reason(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: str
    severity: Severity
    message: str
    summary: str = ""
    """Short phrase for the one-line headline, e.g. "3 critical cases failed"."""


def verdict_of(reasons: list[Reason]) -> Verdict:
    """ERROR beats BLOCKED beats PASS. Warnings never change the verdict."""
    if any(r.severity == "error" for r in reasons):
        return "ERROR"
    if any(r.severity == "block" for r in reasons):
        return "BLOCKED"
    return "PASS"
