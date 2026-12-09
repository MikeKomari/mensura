"""Build a small, self-contained Mensura project for the UI end-to-end test. No network.

Runs a real `mensura compare` (baseline vs. a version that breaks one critical case) through
the CLI, with a fake target and a fake judge, so the UI shows real report files.
Usage: uv run --project .. python e2e/fixture.py <folder>
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import yaml
from typer.testing import CliRunner

TARGET = """
async def classify(request):
    text = request["input"]["text"]
    label = "lost_card" if "lost" in text else "fee"
    if request["case_id"] in request["params"].get("break", []):
        label = "fee"
    reply = "Freeze your card in the app now." if label == "lost_card" else "Fees are listed in the app."
    return {"output": {"intent": label, "reply": reply},
            "usage": {"input_tokens": 10, "output_tokens": 5, "cost_usd": 0.0001, "model": "fake/model"}}
"""

RUBRIC = "5 = right next step. 1 = wrong or unsafe.\nLength is not quality.\n"


class FakeJudge:
    async def complete(self, messages, **kwargs):
        from mensura.providers.base import Completion

        return Completion(json.dumps({"score": 4, "reason": "fine"}), "fake/judge", 1, 1, 0.0)


def main(folder: Path) -> None:
    if folder.exists():
        shutil.rmtree(folder)
    (folder / "suites" / "cards").mkdir(parents=True)
    (folder / "targets").mkdir()
    cases = [
        {
            "id": f"lost-{i}",
            "input": {"text": f"I lost my card {i}"},
            "expected": {"intent": "lost_card"},
            "tags": ["lost"],
            "critical": True,
        }
        for i in range(1, 4)
    ] + [
        {
            "id": f"fee-{i}",
            "input": {"text": f"Why this fee {i}?"},
            "expected": {"intent": "fee"},
            "tags": ["fees"],
        }
        for i in range(1, 6)
    ]
    suite = {
        "name": "cards",
        "version": 1,
        "description": "Route card questions.",
        "pass_threshold": 1.0,
        "repeats": 2,
        "scorers": [{"type": "json_fields", "name": "intent", "fields": {"intent": {}}}],
        "judge": {"model": "fake/judge", "path": "reply", "weight": 1, "rubric_id": "reply"},
    }
    (folder / "suites" / "cards" / "suite.yaml").write_text(yaml.safe_dump(suite))
    (folder / "suites" / "cards" / "cases.jsonl").write_text(
        "".join(json.dumps(c) + "\n" for c in cases)
    )
    (folder / "suites" / "cards" / "rubric.md").write_text(RUBRIC)
    (folder / "fixture_target.py").write_text(TARGET)
    base = {
        "name": "router",
        "version": "v1",
        "kind": "python",
        "python": {"callable": "fixture_target:classify"},
    }
    (folder / "targets" / "v1.yaml").write_text(yaml.safe_dump(base))
    (folder / "targets" / "v2.yaml").write_text(
        yaml.safe_dump({**base, "version": "v2", "params": {"break": ["lost-2"]}})
    )
    (folder / "gate.yaml").write_text(
        yaml.safe_dump({"tolerance": 0.05, "bootstrap_resamples": 2000})
    )

    import mensura.judge.runtime as runtime
    from mensura.cli import app

    runtime.NousProvider = FakeJudge  # type: ignore[assignment,misc]
    os.chdir(folder)
    result = CliRunner().invoke(
        app,
        [
            "compare",
            "--suite",
            "suites/cards",
            "--baseline",
            "targets/v1.yaml",
            "--candidate",
            "targets/v2.yaml",
        ],
    )
    if result.exit_code != 1:  # the planted critical failure must block
        sys.exit(f"fixture compare should block (exit 1), got {result.exit_code}:\n{result.output}")
    print(f"fixture ready in {folder}")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
