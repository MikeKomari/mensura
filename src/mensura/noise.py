"""Noise-floor records (ADR 0012): committed under ``records/noise/<suite>/`` so CI can read them."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

from mensura.compare import ComparisonReport, NoiseFloor
from mensura.runs import write_json_atomic
from mensura.stats import Interval, recommended_tolerance


class NoiseRecord(BaseModel):
    noise_id: str
    created_at: str
    mensura_version: str
    suite_name: str
    suite_hash: str
    target_name: str
    target_version: str
    target_fingerprint: str
    run_a: str
    run_b: str
    primary_metric: str
    repeats: int
    difference: Interval
    standard_error: float
    minimum_detectable_change: float
    recommended_tolerance: float
    method: str
    comparison_id: str
    models: list[str] = []
    """Models the baseline reported. Empty in records written before this field existed."""


def record_from_report(report: ComparisonReport) -> NoiseRecord:
    if (
        report.difference is None
        or report.standard_error is None
        or report.minimum_detectable_change is None
    ):
        raise ValueError("the A/A comparison has no interval; see its errors")
    return NoiseRecord(
        noise_id="noise-" + report.comparison_id.removeprefix("cmp-"),
        created_at=report.created_at,
        mensura_version=report.mensura_version,
        suite_name=report.suite_name,
        suite_hash=report.suite_hash,
        target_name=report.baseline.target_name,
        target_version=report.baseline.target_version,
        target_fingerprint=report.baseline.target_fingerprint,
        run_a=report.baseline.run_id,
        run_b=report.candidate.run_id,
        primary_metric=report.primary_metric,
        repeats=report.baseline.repeats,
        difference=report.difference,
        standard_error=report.standard_error,
        minimum_detectable_change=report.minimum_detectable_change,
        recommended_tolerance=recommended_tolerance(report.standard_error, report.gate.confidence),
        method=report.bootstrap_method or "",
        comparison_id=report.comparison_id,
        models=sorted(report.baseline.models),
    )


def write_noise_record(records_dir: str | Path, record: NoiseRecord) -> Path:
    path = Path(records_dir) / "noise" / record.suite_name / f"{record.noise_id}.json"
    write_json_atomic(path, record.model_dump(mode="json"))
    return path


def list_noise(records_dir: str | Path, suite_name: str | None = None) -> list[NoiseRecord]:
    base = Path(records_dir) / "noise"
    if not base.is_dir():
        return []
    files = base.glob(f"{suite_name}/*.json") if suite_name else base.glob("*/*.json")
    records = [NoiseRecord.model_validate_json(f.read_text(encoding="utf-8")) for f in files]
    return sorted(records, key=lambda r: r.created_at)


def find_noise_floor(
    records_dir: str | Path,
    suite_name: str,
    suite_hash: str,
    target_name: str,
    fingerprint: str,
    models: list[str] | None = None,
) -> NoiseFloor | None:
    """Noise floor for this suite version and target, pooled over all matching records.

    Records on the exact baseline fingerprint are preferred; otherwise only records whose
    baseline reported the same model(s) are pooled, so a model change never inherits noise. One A/A run can miss rare
    variation (a run may see none at all), so the standard error and recommended tolerance are
    the largest seen across the pooled records; the interval shown is the latest one.
    """
    candidates = [
        r
        for r in list_noise(records_dir, suite_name)
        if r.suite_hash == suite_hash and r.target_name == target_name
    ]
    if not candidates:
        return None
    exact = [r for r in candidates if r.target_fingerprint == fingerprint]
    if models:
        # Another model's noise says nothing about this one: without exact records, pool only
        # records from the same model(s). Old records without models are not comparable.
        candidates = [r for r in candidates if sorted(r.models) == sorted(models)]
    pool = exact or candidates
    if not pool:
        return None
    chosen = pool[-1]
    return NoiseFloor(
        noise_id=chosen.noise_id,
        created_at=chosen.created_at,
        difference=chosen.difference,
        standard_error=max(r.standard_error for r in pool),
        recommended_tolerance=max(r.recommended_tolerance for r in pool),
        exact_baseline=bool(exact),
        measurements=len(pool),
    )
