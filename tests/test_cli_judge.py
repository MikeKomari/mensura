"""End to end: an uncalibrated judge never blocks; calibration decides whether it counts."""

import json
from pathlib import Path

import pytest
import yaml
from conftest import BASIC_CONFIG, basic_cases, write_suite
from fake_provider import FakeProvider
from typer.testing import CliRunner

from mensura.calibrate import Label, append_label
from mensura.cli import app

RUBRIC = "5 = the label matches the reference. 1 = it does not.\nLength is not quality.\n"


def agrees_with_reference(system: str, user: str) -> str:
    reference = user.split("REFERENCE", 1)[1].split("RESPONSE TO SCORE", 1)[0]
    subject = user.split("RESPONSE TO SCORE", 1)[1].strip()
    return json.dumps({"score": 5 if f'"label": "{subject}"' in reference else 1, "reason": "r"})


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    provider = FakeProvider(agrees_with_reference)
    monkeypatch.setattr("mensura.judge.runtime.NousProvider", lambda: provider)
    config = {**BASIC_CONFIG, "judge": {"model": "openai/gpt-x", "path": "label", "weight": 1.0}}
    write_suite(tmp_path / "suites" / "basic", config, basic_cases(60), rubric=RUBRIC)
    (tmp_path / "gate.yaml").write_text(
        yaml.safe_dump({"tolerance": 0.1, "bootstrap_resamples": 2000})
    )
    (tmp_path / "targets").mkdir()
    target = {
        "name": "fake",
        "version": "1",
        "kind": "python",
        "python": {"callable": "fake_targets:classify"},
    }
    (tmp_path / "targets" / "t.yaml").write_text(yaml.safe_dump(target))
    return tmp_path


def _labels(project: Path, n: int, human_agrees: bool = True) -> None:
    for i in range(n):
        expected = "yes" if i % 2 else "no"
        shown = expected if i % 3 else ("no" if expected == "yes" else "yes")  # a third are wrong
        correct = shown == expected
        verdict = "pass" if correct == human_agrees else "fail"
        append_label(
            project / "labels" / "basic" / "default.jsonl",
            Label(
                label_id=f"l{i}",
                suite="basic",
                rubric="default",
                case_id=f"c{i}",
                output={"label": shown},
                labeller="ana",
                verdict=verdict,
            ),
        )


def _compare() -> object:
    return CliRunner().invoke(
        app,
        [
            "compare",
            "--suite",
            "suites/basic",
            "--baseline",
            "targets/t.yaml",
            "--candidate",
            "targets/t.yaml",
        ],
    )


def test_uncalibrated_judge_is_announced_and_not_used(project: Path) -> None:
    result = _compare()
    assert result.exit_code == 0, result.output
    assert result.stdout.startswith("⚠️ Judge not calibrated, not used for blocking.")


def test_calibrate_then_judge_counts(project: Path) -> None:
    _labels(project, 60)
    result = CliRunner().invoke(app, ["calibrate", "--suite", "suites/basic"])
    assert result.exit_code == 0, result.output
    assert "agrees with people on 100% of 60 labels" in result.stdout
    records = list((project / "records" / "calibration" / "basic").glob("*.json"))
    assert len(records) == 1 and json.loads(records[0].read_text())["passed"] is True

    result = _compare()
    assert result.exit_code == 0, result.output
    assert result.stdout.startswith("✅ PASS")


def test_calibrate_disagreeing_judge_exits_1(project: Path) -> None:
    _labels(project, 60, human_agrees=False)
    result = CliRunner().invoke(app, ["calibrate", "--suite", "suites/basic"])
    assert result.exit_code == 1, result.output
    assert result.stdout.startswith("❌ Not trusted")
    assert _compare().stdout.startswith("⚠️ Judge not calibrated")


def test_calibrate_with_too_few_labels_exits_2(project: Path) -> None:
    _labels(project, 10)
    result = CliRunner().invoke(app, ["calibrate", "--suite", "suites/basic"])
    assert result.exit_code == 2
    assert "need at least 50" in result.output
