import asyncio
import json
from pathlib import Path

import pytest
from fake_provider import FakeProvider

from mensura.cache import ResponseCache
from mensura.calibrate import CalibrationRecord, write_calibration
from mensura.gate import GateConfig
from mensura.judge.core import Judge, rubric_hash
from mensura.judge.status import judge_status
from mensura.suite import Case, JudgeSettings, load_suite
from mensura.targets.runtime import TargetCallError

RUBRIC = "Score 1-5. 5 = correct and polite. 1 = wrong.\nLength is not quality.\n"
CASE = Case(id="c1", input={"text": "hi"}, expected={"label": "x"})


def _judge(provider: FakeProvider, cache: ResponseCache | None = None) -> Judge:
    return Judge(JudgeSettings(model="openai/gpt-x", path="reply"), RUBRIC, provider, cache)


def test_score_normalizes_and_applies_pass_score() -> None:
    judge = _judge(FakeProvider())
    good = asyncio.run(judge.score(CASE, {"reply": "a good answer"}))
    bad = asyncio.run(judge.score(CASE, {"reply": "nope"}))
    assert (good.result.score, good.result.passed, good.raw_score) == (1.0, True, 5)
    assert (bad.result.score, bad.result.passed, bad.raw_score) == (0.0, False, 1)
    assert "5/5" in good.result.detail


def test_judge_sees_only_the_configured_path() -> None:
    provider = FakeProvider()
    asyncio.run(_judge(provider).score(CASE, {"reply": "good", "secret": "ignored"}))
    assert "ignored" not in provider.calls[0][1]


def test_malformed_output_retries_once_then_errors() -> None:
    replies = iter(["not json", json.dumps({"score": 4, "reason": "ok"})])
    judge = _judge(FakeProvider(lambda s, u: next(replies)))
    assert asyncio.run(judge.score(CASE, {"reply": "x"})).raw_score == 4

    judge = _judge(FakeProvider(lambda s, u: json.dumps({"score": 9, "reason": "x"})))
    with pytest.raises(TargetCallError, match="malformed"):
        asyncio.run(judge.score(CASE, {"reply": "x"}))


def test_judge_cache_returns_identical_result(tmp_path: Path) -> None:
    provider = FakeProvider()
    cache = ResponseCache(tmp_path / "c.sqlite")
    first = asyncio.run(_judge(provider, cache).score(CASE, {"reply": "good"}))
    second = asyncio.run(_judge(provider, cache).score(CASE, {"reply": "good"}))
    assert len(provider.calls) == 1
    assert first.fresh and not second.fresh
    assert first.result == second.result


def test_rubric_must_say_length_is_not_quality() -> None:
    with pytest.raises(ValueError, match="length"):
        Judge(JudgeSettings(model="m"), "Score 1-5.", FakeProvider(), None)


def test_pairwise_runs_both_orders_and_maps_winner() -> None:
    provider = FakeProvider()
    outcome = asyncio.run(
        _judge(provider).compare_pair(CASE, {"reply": "bad"}, {"reply": "good"}, seed=1)
    )
    assert len(provider.calls) == 2
    assert outcome.consistent and outcome.winner == "candidate"


def test_pairwise_position_bias_becomes_a_tie() -> None:
    # A judge that always picks the first response is inconsistent across the two orders.
    judge = _judge(FakeProvider(lambda s, u: json.dumps({"winner": "A", "reason": "first"})))
    outcome = asyncio.run(judge.compare_pair(CASE, {"reply": "x"}, {"reply": "y"}, seed=1))
    assert not outcome.consistent and outcome.winner == "tie"


def _record(suite_dir: Path, **kw: object) -> CalibrationRecord:
    suite = load_suite(suite_dir)
    assert suite.rubric is not None
    base: dict[str, object] = {
        "calibration_id": "cal-1",
        "created_at": "2026-12-07T00:00:00+00:00",
        "suite_name": suite.name,
        "suite_hash": suite.suite_hash,
        "rubric_id": "default",
        "rubric_hash": rubric_hash(suite.rubric),
        "judge_model": "openai/gpt-x",
        "pass_score": 4,
        "label_count": 60,
        "labellers": ["ana"],
        "agreement": 0.9,
        "kappa": 0.8,
        "weighted_kappa": None,
        "confusion": {},
        "min_agreement": 0.8,
        "min_kappa": 0.6,
        "min_labels": 50,
        "passed": True,
        "explanation": "ok",
        "disagreements": [],
    }
    base.update(kw)
    return CalibrationRecord.model_validate(base)


@pytest.fixture
def judged_suite(tmp_path: Path) -> Path:
    from conftest import BASIC_CONFIG, basic_cases, write_suite

    config = {**BASIC_CONFIG, "judge": {"model": "openai/gpt-x", "path": "label"}}
    return write_suite(tmp_path / "suites" / "basic", config, basic_cases(), rubric=RUBRIC)


def test_status_uncalibrated_calibrated_and_stale(judged_suite: Path, tmp_path: Path) -> None:
    suite = load_suite(judged_suite)
    gate = GateConfig(tolerance=0.05)
    records = tmp_path / "records"
    assert judge_status(suite, gate, records).state == "uncalibrated"

    write_calibration(records, _record(judged_suite))
    status = judge_status(suite, gate, records)
    assert status.state == "calibrated" and status.trusted

    write_calibration(
        records, _record(judged_suite, calibration_id="cal-2", created_at="2026-12-08", kappa=0.4)
    )
    assert judge_status(suite, gate, records).state == "uncalibrated"  # latest record wins

    (judged_suite / "rubric.md").write_text(RUBRIC + "Be strict.\n", encoding="utf-8")
    assert judge_status(load_suite(judged_suite), gate, records).state == "stale"
