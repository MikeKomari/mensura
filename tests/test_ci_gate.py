"""scripts/ci_gate.sh, the logic inside the GitHub Action: base commit vs. working tree, fail closed."""

import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "scripts" / "ci_gate.sh"

TARGET = """
async def classify(request):
    broken = request["case_id"] in request["params"].get("break", [])
    label = "no" if broken else request["input"]["label"]
    return {"output": {"label": label}, "usage": {"cost_usd": 0.0001, "model": "fake/m"}}
"""


def git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        },
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    (r / "suites" / "s").mkdir(parents=True)
    (r / "targets").mkdir()
    cases = [
        {"id": f"c{i}", "input": {"label": "yes"}, "expected": {"label": "yes"}, "critical": i == 0}
        for i in range(8)
    ]
    (r / "suites" / "s" / "suite.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "s",
                "version": 1,
                "pass_threshold": 1.0,
                "repeats": 2,
                "scorers": [{"type": "json_fields", "fields": {"label": {}}}],
            }
        )
    )
    (r / "suites" / "s" / "cases.jsonl").write_text("".join(json.dumps(c) + "\n" for c in cases))
    (r / "gate_target.py").write_text(TARGET)
    (r / "targets" / "t.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "t",
                "version": "1",
                "kind": "python",
                "python": {"callable": "gate_target:classify"},
            }
        )
    )
    (r / "gate.yaml").write_text(yaml.safe_dump({"tolerance": 0.05, "bootstrap_resamples": 2000}))
    git(r, "init", "-q", "-b", "main")
    git(r, "add", ".")
    git(r, "commit", "-q", "-m", "base")
    return r


def gate(repo: Path, out: Path, target: str = "targets/t.yaml") -> tuple[int, str]:
    env = {
        **os.environ,
        "MENSURA_SUITE": "suites/s",
        "MENSURA_TARGET": target,
        "MENSURA_BASE_REF": "main",
        "MENSURA_OUT": str(out),
        "MENSURA_HOME": str(ROOT),
        "MENSURA_WORKSPACE": str(repo),
    }
    env.pop("GITHUB_OUTPUT", None)
    proc = subprocess.run(
        ["bash", str(SCRIPT)], cwd=repo, env=env, capture_output=True, text=True, timeout=300
    )
    summary = (out / "summary.md").read_text() if (out / "summary.md").exists() else ""
    return proc.returncode, summary


def test_unchanged_pull_request_passes(repo: Path, tmp_path: Path) -> None:
    code, summary = gate(repo, tmp_path / "out")
    assert code == 0, summary
    assert "✅ **PASS**" in summary


def test_broken_critical_case_blocks(repo: Path, tmp_path: Path) -> None:
    target = yaml.safe_load((repo / "targets" / "t.yaml").read_text())
    (repo / "targets" / "t.yaml").write_text(
        yaml.safe_dump({**target, "version": "2", "params": {"break": ["c0"]}})
    )
    code, summary = gate(repo, tmp_path / "out")
    assert code == 1, summary
    assert "❌ **BLOCKED**" in summary and "c0" in summary


def test_target_missing_on_base_is_an_error(repo: Path, tmp_path: Path) -> None:
    (repo / "targets" / "new.yaml").write_text((repo / "targets" / "t.yaml").read_text())
    code, summary = gate(repo, tmp_path / "out", target="targets/new.yaml")
    assert code == 2
    assert "ERROR" in summary and "does not exist on the base commit" in summary
