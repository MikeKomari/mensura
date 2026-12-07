"""Noise-floor lookup: exact baseline first; otherwise only the same model(s); never another model's."""

from pathlib import Path

from mensura.noise import NoiseRecord, find_noise_floor, write_noise_record
from mensura.stats import Interval


def _record(i: int, fingerprint: str, models: list[str], se: float) -> NoiseRecord:
    return NoiseRecord(
        noise_id=f"noise-{i}",
        created_at=f"2026-12-07T10:0{i}:00+00:00",
        mensura_version="0.1.0",
        suite_name="s",
        suite_hash="h",
        target_name="router",
        target_version="v1",
        target_fingerprint=fingerprint,
        run_a="a",
        run_b="b",
        primary_metric="score",
        repeats=3,
        difference=Interval(mean=0.0, low=0.0, high=0.02, confidence=0.95),
        standard_error=se,
        minimum_detectable_change=2.8 * se,
        recommended_tolerance=4.3 * se,
        method="percentile",
        comparison_id=f"cmp-{i}",
        models=models,
    )


def test_model_change_does_not_inherit_noise(tmp_path: Path) -> None:
    write_noise_record(tmp_path, _record(1, "fp-gemini", ["google/gemini"], 0.013))
    write_noise_record(tmp_path, _record(2, "fp-old", [], 0.030))  # written before models existed
    assert (
        find_noise_floor(tmp_path, "s", "h", "router", "fp-deepseek", models=["deepseek/flash"])
        is None
    )


def test_same_model_pools_and_exact_wins(tmp_path: Path) -> None:
    write_noise_record(tmp_path, _record(1, "fp-1", ["m/x"], 0.010))
    write_noise_record(tmp_path, _record(2, "fp-2", ["m/x"], 0.020))
    pooled = find_noise_floor(tmp_path, "s", "h", "router", "fp-3", models=["m/x"])
    assert pooled is not None and not pooled.exact_baseline
    assert pooled.measurements == 2 and pooled.standard_error == 0.020  # most conservative
    exact = find_noise_floor(tmp_path, "s", "h", "router", "fp-1", models=["m/x"])
    assert exact is not None and exact.exact_baseline and exact.standard_error == 0.010
