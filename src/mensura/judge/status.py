"""Decide whether the judge may count toward the verdict (ADR 0005)."""

from __future__ import annotations

from pathlib import Path

from mensura.compare import JudgeStatus
from mensura.gate import GateConfig
from mensura.suite import Suite


def judge_status(suite: Suite, gate: GateConfig, records: Path) -> JudgeStatus:
    if suite.config.judge is None:
        return JudgeStatus()
    return JudgeStatus(
        state="uncalibrated",
        model=suite.config.judge.model,
        explanation="No calibration record exists yet.",
    )
