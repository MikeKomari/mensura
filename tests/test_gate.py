"""Gate behaviour on synthetic runs: the brief's must-pass scenarios."""

from pathlib import Path
from typing import Any

import numpy as np
from conftest import write_suite

from mensura.compare import JudgeStatus, NoiseFloor, compare
from mensura.gate import GateConfig
from mensura.runs import Manifest, RepeatRecord
from mensura.scorers.base import ScoreResult
from mensura.stats import Interval, recommended_tolerance
from mensura.suite import Suite, load_suite

N_CASES = 50
REPEATS = 3


def make_suite(tmp_path: Path, critical: tuple[int, ...] = (), judge: bool = False) -> Suite:
    config: dict[str, Any] = {
        "name": "synthetic",
        "version": 1,
        "pass_threshold": 1.0,
        "scorers": [{"type": "json_fields", "name": "label", "fields": {"label": {}}}],
    }
    if judge:
        config["scorers"][0]["weight"] = 0
        config["judge"] = {"model": "openai/judge", "path": "reply"}
    cases = [
        {
            "id": f"c{i}",
            "input": {"text": f"t{i}"},
            "expected": {"label": "x"},
            "tags": ["t"],
            "critical": i in critical,
        }
        for i in range(N_CASES)
    ]
    return load_suite(write_suite(tmp_path / "suite", config, cases, rubric="r" if judge else None))


def manifest(suite: Suite, run_id: str, **extra: Any) -> Manifest:
    data: dict[str, Any] = dict(
        run_id=run_id,
        status="completed",
        mensura_version="t",
        suite_name=suite.name,
        suite_path=suite.path,
        suite_hash=suite.suite_hash,
        target_name="t",
        target_version="v",
        target_kind="python",
        target_fingerprint="fp",
        repeats=REPEATS,
        use_cache=True,
        started_at="2026-01-01T00:00:00Z",
    )
    data.update(extra)
    return Manifest(**data)


def records(
    probs: np.ndarray,
    seed: int,
    cost: float = 0.001,
    error_at: tuple[str, int] | None = None,
    force_fail: tuple[str, int] | None = None,
) -> list[RepeatRecord]:
    rng = np.random.default_rng(seed)
    out = []
    for i, p in enumerate(probs):
        for r in range(REPEATS):
            cid = f"c{i}"
            if error_at == (cid, r):
                out.append(RepeatRecord(case_id=cid, repeat=r, error="HTTP 503"))
                continue
            ok = bool(rng.random() < p) and force_fail != (cid, r)
            out.append(
                RepeatRecord(
                    case_id=cid,
                    repeat=r,
                    output={"label": "x" if ok else "y"},
                    latency_ms=100.0,
                    cost_usd=cost,
                    scores={"label": ScoreResult(score=1.0 if ok else 0.0, passed=ok)},
                )
            )
    return out


def realistic_probs(seed: int = 0) -> np.ndarray:
    """Most cases are always right or always wrong at temperature 0; a few are unstable."""
    rng = np.random.default_rng(seed)
    return rng.choice([1.0, 0.0, 0.6], size=N_CASES, p=[0.8, 0.1, 0.1])


GATE = GateConfig(tolerance=0.05, bootstrap_resamples=2000)


def test_aa_rarely_blocks_at_recommended_tolerance(tmp_path: Path) -> None:
    """ADR 0016: at 4.3 x the A/A standard error, unchanged versions block about 5% of the time."""
    suite = make_suite(tmp_path)
    probs = realistic_probs()
    probe = GateConfig(tolerance=1.0, bootstrap_resamples=2000)
    ses = [
        compare(
            suite,
            manifest(suite, "a"),
            records(probs, s),
            manifest(suite, "b"),
            records(probs, s + 500),
            probe,
        ).standard_error
        for s in range(30)
    ]
    tolerance = recommended_tolerance(float(np.median([x for x in ses if x])))
    gate = GateConfig(tolerance=tolerance, bootstrap_resamples=2000)
    blocked = sum(
        compare(
            suite,
            manifest(suite, "a"),
            records(probs, s),
            manifest(suite, "b"),
            records(probs, s + 1000),
            gate,
        ).verdict
        == "BLOCKED"
        for s in range(200)
    )
    assert blocked / 200 <= 0.07, blocked


def test_aa_with_generous_tolerance_never_blocks(tmp_path: Path) -> None:
    suite = make_suite(tmp_path)
    probs = realistic_probs()
    gate = GateConfig(tolerance=0.15, bootstrap_resamples=2000)
    for seed in range(50):
        report = compare(
            suite,
            manifest(suite, "a"),
            records(probs, seed),
            manifest(suite, "b"),
            records(probs, seed + 1000),
            gate,
        )
        assert report.verdict == "PASS", report.headline


def test_identical_runs_pass_with_zero_difference(tmp_path: Path) -> None:
    suite = make_suite(tmp_path)
    recs = records(realistic_probs(), 1)
    report = compare(suite, manifest(suite, "a"), recs, manifest(suite, "b"), recs, GATE)
    assert report.verdict == "PASS"
    assert report.difference is not None and report.difference.mean == 0


def test_planted_regression_is_blocked(tmp_path: Path) -> None:
    suite = make_suite(tmp_path)
    base = realistic_probs()
    worse = base.copy()
    worse[:20] = np.minimum(worse[:20], 0.4)  # 20 of 50 cases get much less reliable
    report = compare(
        suite, manifest(suite, "a"), records(base, 1), manifest(suite, "b"), records(worse, 2), GATE
    )
    assert report.verdict == "BLOCKED"
    assert [r.code for r in report.reasons if r.severity == "block"] == ["worse_than_tolerance"]
    assert report.difference is not None and report.difference.high < 0


def test_failing_critical_case_blocks_even_when_average_improves(tmp_path: Path) -> None:
    suite = make_suite(tmp_path, critical=(0,))
    base = np.full(N_CASES, 0.7)
    base[0] = 1.0
    better = np.ones(N_CASES)
    report = compare(
        suite,
        manifest(suite, "a"),
        records(base, 1),
        manifest(suite, "b"),
        records(better, 2, force_fail=("c0", 2)),
        GATE,
    )
    assert report.difference is not None and report.difference.low > 0  # clearly better on average
    assert report.verdict == "BLOCKED"
    assert report.critical_failures == ["c0"]
    assert any(r.code == "critical_failed" for r in report.reasons)


def test_majority_policy_tolerates_one_of_three(tmp_path: Path) -> None:
    suite = make_suite(tmp_path, critical=(0,))
    probs = np.ones(N_CASES)
    gate = GATE.model_copy(update={"critical_policy": "majority"})
    report = compare(
        suite,
        manifest(suite, "a"),
        records(probs, 1),
        manifest(suite, "b"),
        records(probs, 2, force_fail=("c0", 1)),
        gate,
    )
    assert report.verdict == "PASS"


def test_any_error_makes_the_verdict_error(tmp_path: Path) -> None:
    suite = make_suite(tmp_path)
    probs = np.ones(N_CASES)
    report = compare(
        suite,
        manifest(suite, "a"),
        records(probs, 1),
        manifest(suite, "b"),
        records(probs, 2, error_at=("c5", 0)),
        GATE,
    )
    assert report.verdict == "ERROR"
    assert any(r.code == "errors" for r in report.reasons)


def test_incomplete_or_aborted_run_is_error(tmp_path: Path) -> None:
    suite = make_suite(tmp_path)
    recs = records(np.ones(N_CASES), 1)
    aborted = manifest(suite, "b", status="aborted", abort_reason="budget cap reached")
    assert compare(suite, manifest(suite, "a"), recs, aborted, recs, GATE).verdict == "ERROR"
    assert (
        compare(suite, manifest(suite, "a"), recs, manifest(suite, "b"), recs[:-1], GATE).verdict
        == "ERROR"
    )


def test_suite_change_is_error(tmp_path: Path) -> None:
    suite = make_suite(tmp_path)
    recs = records(np.ones(N_CASES), 1)
    report = compare(
        suite, manifest(suite, "a", suite_hash="old"), recs, manifest(suite, "b"), recs, GATE
    )
    assert report.verdict == "ERROR"
    assert any(r.code == "suite_changed" for r in report.reasons)


def test_judge_only_suite_with_uncalibrated_judge_is_error(tmp_path: Path) -> None:
    suite = make_suite(tmp_path, judge=True)
    recs = records(np.ones(N_CASES), 1)
    judge = JudgeStatus(state="uncalibrated", model="openai/judge")
    report = compare(
        suite, manifest(suite, "a"), recs, manifest(suite, "b"), recs, GATE, judge=judge
    )
    assert report.verdict == "ERROR"
    assert any(r.code == "no_trusted_metric" for r in report.reasons)
    assert report.judge_line is not None and report.judge_line.startswith("Judge not calibrated")


def test_cost_regression_warns_or_blocks(tmp_path: Path) -> None:
    suite = make_suite(tmp_path)
    probs = np.ones(N_CASES)
    base, cand = records(probs, 1, cost=0.001), records(probs, 2, cost=0.002)
    warn = compare(suite, manifest(suite, "a"), base, manifest(suite, "b"), cand, GATE)
    assert warn.verdict == "PASS" and any("Cost per call rose by 100%" in w for w in warn.warnings)
    gate = GATE.model_copy(
        update={"cost_regression": GATE.cost_regression.model_copy(update={"action": "block"})}
    )
    assert (
        compare(suite, manifest(suite, "a"), base, manifest(suite, "b"), cand, gate).verdict
        == "BLOCKED"
    )


def test_tolerance_tighter_than_noise_is_flagged(tmp_path: Path) -> None:
    suite = make_suite(tmp_path)
    recs = records(np.ones(N_CASES), 1)
    noise = NoiseFloor(
        noise_id="n1",
        created_at="2026-01-01",
        difference=Interval(mean=0, low=-0.04, high=0.04, confidence=0.95),
        standard_error=0.02,
        recommended_tolerance=0.086,
        exact_baseline=True,
    )
    report = compare(
        suite, manifest(suite, "a"), recs, manifest(suite, "b"), recs, GATE, noise=noise
    )
    assert any(
        "tighter than the measured noise allows" in w and "about 29%" in w for w in report.warnings
    )
    missing = compare(suite, manifest(suite, "a"), recs, manifest(suite, "b"), recs, GATE)
    assert any("noise floor has not been measured" in w for w in missing.warnings)
