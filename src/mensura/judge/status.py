"""Decide whether the judge may count toward the verdict (ADR 0005)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from mensura.calibrate import list_calibrations
from mensura.compare import JudgeStatus
from mensura.gate import GateConfig
from mensura.judge.core import judge_hash
from mensura.suite import Suite


def judge_status(suite: Suite, gate: GateConfig, records: Path) -> JudgeStatus:
    """Calibrated only when the latest matching record passed the current thresholds.

    A record matches when judge model, rubric hash and suite hash are all unchanged; a record
    for an older suite or rubric makes the judge "stale", which counts as uncalibrated.
    """
    settings = suite.config.judge
    if settings is None or suite.rubric is None:
        return JudgeStatus()
    current_rubric = judge_hash(settings, suite.rubric)
    history = [
        r for r in list_calibrations(records, suite.name) if r.rubric_id == settings.rubric_id
    ]
    matching = [
        r
        for r in history
        if r.judge_model == settings.model
        and r.rubric_hash == current_rubric
        and r.suite_hash == suite.suite_hash
    ]
    if not matching:
        state: Literal["stale", "uncalibrated"] = "stale" if history else "uncalibrated"
        why = (
            "The judge model, rubric or suite changed since the last calibration; run `mensura calibrate` again."
            if history
            else "No calibration record exists yet; label at least 50 outputs and run `mensura calibrate`."
        )
        return JudgeStatus(state=state, model=settings.model, explanation=why)
    latest = matching[-1]
    thresholds = gate.judge
    trusted = (
        latest.label_count >= thresholds.min_labels
        and latest.agreement >= thresholds.min_agreement
        and latest.kappa is not None
        and latest.kappa >= thresholds.min_kappa
    )
    return JudgeStatus(
        state="calibrated" if trusted else "uncalibrated",
        model=settings.model,
        calibration_id=latest.calibration_id,
        agreement=latest.agreement,
        kappa=latest.kappa,
        label_count=latest.label_count,
        explanation="" if trusted else latest.explanation,
    )
