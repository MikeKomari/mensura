import json
from pathlib import Path

import pytest
import yaml
from conftest import BASIC_CONFIG, basic_cases, write_suite
from typer.testing import CliRunner

from mensura.cli import app

runner = CliRunner()


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    write_suite(tmp_path / "suites" / "basic", BASIC_CONFIG, basic_cases(20, critical=(3,)))
    (tmp_path / "gate.yaml").write_text(
        yaml.safe_dump({"tolerance": 0.1, "bootstrap_resamples": 2000})
    )
    targets = tmp_path / "targets"
    targets.mkdir()
    base = {
        "name": "fake",
        "version": "1",
        "kind": "python",
        "python": {"callable": "fake_targets:classify"},
    }
    (targets / "baseline.yaml").write_text(yaml.safe_dump(base))
    worse = {
        **base,
        "version": "2-worse",
        "params": {"flip": [f"c{i}" for i in (0, 2, 4, 6, 8, 10)]},
    }
    (targets / "worse.yaml").write_text(yaml.safe_dump(worse))
    critical = {**base, "version": "3-critical", "params": {"flip": ["c3"]}}
    (targets / "critical.yaml").write_text(yaml.safe_dump(critical))
    broken = {**base, "version": "4", "python": {"callable": "fake_targets:broken"}}
    (targets / "broken.yaml").write_text(yaml.safe_dump(broken))
    return tmp_path


def invoke(*args: str) -> object:
    return runner.invoke(app, list(args))


def test_aa_compare_passes_exit_0(project: Path) -> None:
    result = invoke(
        "compare",
        "--suite",
        "suites/basic",
        "--baseline",
        "targets/baseline.yaml",
        "--candidate",
        "targets/baseline.yaml",
        "--markdown-out",
        "out/summary.md",
    )
    assert result.exit_code == 0, result.output
    assert result.stdout.startswith("✅ PASS")
    summary = (project / "out" / "summary.md").read_text()
    assert summary.splitlines()[2].startswith("✅ **PASS**")
    folders = list((project / ".mensura" / "comparisons").iterdir())
    assert {p.name for p in folders[0].iterdir()} == {"report.json", "report.md", "report.html"}


def test_planted_regression_is_blocked_exit_1(project: Path) -> None:
    result = invoke(
        "compare",
        "--suite",
        "suites/basic",
        "--baseline",
        "targets/baseline.yaml",
        "--candidate",
        "targets/worse.yaml",
    )
    assert result.exit_code == 1, result.output
    assert "BLOCKED" in result.stdout


def test_critical_failure_blocks_exit_1(project: Path) -> None:
    result = invoke(
        "compare",
        "--suite",
        "suites/basic",
        "--baseline",
        "targets/baseline.yaml",
        "--candidate",
        "targets/critical.yaml",
    )
    assert result.exit_code == 1
    report = json.loads(
        next((project / ".mensura" / "comparisons").glob("*/report.json")).read_text()
    )
    assert report["critical_failures"] == ["c3"]


@pytest.mark.parametrize(
    "args",
    [
        [
            "compare",
            "--suite",
            "suites/basic",
            "--baseline",
            "targets/baseline.yaml",
            "--candidate",
            "targets/broken.yaml",
        ],
        [
            "compare",
            "--suite",
            "suites/basic",
            "--baseline",
            "targets/baseline.yaml",
            "--candidate",
            "targets/missing.yaml",
        ],
        [
            "compare",
            "--suite",
            "suites/missing",
            "--baseline",
            "targets/baseline.yaml",
            "--candidate",
            "targets/baseline.yaml",
        ],
        [
            "compare",
            "--suite",
            "suites/basic",
            "--baseline-run",
            "nope",
            "--candidate",
            "targets/baseline.yaml",
        ],
        [
            "compare",
            "--suite",
            "suites/basic",
            "--baseline",
            "targets/baseline.yaml",
            "--candidate",
            "targets/baseline.yaml",
            "--gate",
            "missing.yaml",
        ],
        ["compare", "--suite", "suites/basic"],
        ["run", "--suite", "suites/basic", "--target", "targets/broken.yaml", "--budget-usd", "0"],
        ["calibrate"],
        ["anonymize"],
        ["serve", "--host", "0.0.0.0"],  # public bind without MENSURA_SERVE_PASSWORD
    ],
)
def test_errors_exit_2_never_0(
    project: Path, args: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("MENSURA_SERVE_PASSWORD", raising=False)
    result = invoke(*args)
    assert result.exit_code == 2, result.output


def test_run_reuses_runs_by_id(project: Path) -> None:
    first = invoke("run", "--suite", "suites/basic", "--target", "targets/baseline.yaml")
    assert first.exit_code == 0
    run_id = first.stdout.strip().splitlines()[-1]
    result = invoke(
        "compare", "--suite", "suites/basic", "--baseline-run", run_id, "--candidate-run", run_id
    )
    assert result.exit_code == 0


def test_noise_writes_a_committed_record(project: Path) -> None:
    result = invoke("noise", "--suite", "suites/basic", "--target", "targets/baseline.yaml")
    assert result.exit_code == 0, result.output
    assert "noise floor:" in result.stdout and "recommended tolerance" in result.stdout
    records = list((project / "records" / "noise" / "basic").glob("*.json"))
    assert len(records) == 1
    record = json.loads(records[0].read_text())
    assert record["run_a"] != record["run_b"]
    # The next comparison picks the record up as its noise floor.
    invoke(
        "compare",
        "--suite",
        "suites/basic",
        "--baseline",
        "targets/baseline.yaml",
        "--candidate",
        "targets/baseline.yaml",
    )
    report = json.loads(
        sorted((project / ".mensura" / "comparisons").glob("*/report.json"))[-1].read_text()
    )
    assert report["noise_floor"]["noise_id"] == record["noise_id"]
