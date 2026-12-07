import json
from pathlib import Path
from typing import Any

import pytest
import yaml


def write_suite(
    folder: Path, config: dict[str, Any], cases: list[dict[str, Any]], rubric: str | None = None
) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "suite.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    (folder / "cases.jsonl").write_text(
        "\n".join(json.dumps(c) for c in cases) + "\n", encoding="utf-8"
    )
    if rubric is not None:
        (folder / "rubric.md").write_text(rubric, encoding="utf-8")
    return folder


BASIC_CONFIG: dict[str, Any] = {
    "name": "basic",
    "version": 1,
    "pass_threshold": 1.0,
    "scorers": [{"type": "json_fields", "fields": {"label": {"normalize": ["casefold"]}}}],
}


def basic_cases(n: int = 4, critical: tuple[int, ...] = ()) -> list[dict[str, Any]]:
    return [
        {
            "id": f"c{i}",
            "input": {"text": f"t{i}"},
            "expected": {"label": "yes" if i % 2 else "no"},
            "tags": ["odd" if i % 2 else "even"],
            "critical": i in critical,
        }
        for i in range(n)
    ]


@pytest.fixture
def basic_suite(tmp_path: Path) -> Path:
    return write_suite(tmp_path / "suites" / "basic", BASIC_CONFIG, basic_cases())
