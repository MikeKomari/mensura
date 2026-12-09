import json
from pathlib import Path

import pytest
from conftest import BASIC_CONFIG, basic_cases, write_suite

from mensura.scorers.base import ResponseMeta
from mensura.scoring import score_repeat
from mensura.suite import SuiteError, load_suite


def test_load_suite_and_hash_is_stable(basic_suite: Path) -> None:
    suite = load_suite(basic_suite)
    assert suite.name == "basic"
    assert [c.id for c in suite.cases] == ["c0", "c1", "c2", "c3"]
    assert suite.config.repeats == 3
    assert load_suite(basic_suite).suite_hash == suite.suite_hash


def test_hash_changes_when_a_case_changes(basic_suite: Path) -> None:
    before = load_suite(basic_suite).suite_hash
    cases = basic_suite / "cases.jsonl"
    cases.write_text(cases.read_text().replace('"t1"', '"t1 edited"'))
    assert load_suite(basic_suite).suite_hash != before


def test_duplicate_ids_rejected_with_line(tmp_path: Path) -> None:
    cases = [*basic_cases(2), basic_cases(1)[0]]
    folder = write_suite(tmp_path / "s", BASIC_CONFIG, cases)
    with pytest.raises(SuiteError, match=r"cases.jsonl:3: duplicate case id 'c0'"):
        load_suite(folder)


def test_invalid_json_line_rejected(tmp_path: Path) -> None:
    folder = write_suite(tmp_path / "s", BASIC_CONFIG, basic_cases(1))
    with (folder / "cases.jsonl").open("a") as fh:
        fh.write("{not json\n")
    with pytest.raises(SuiteError, match=r"cases.jsonl:2: invalid JSON"):
        load_suite(folder)


def test_missing_expected_field_rejected(tmp_path: Path) -> None:
    cases = basic_cases(1)
    cases[0]["expected"] = {"other": 1}
    folder = write_suite(tmp_path / "s", BASIC_CONFIG, cases)
    with pytest.raises(SuiteError, match="expected has no field 'label'"):
        load_suite(folder)


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        ({"scorers": [{"type": "exact"}, {"type": "exact"}]}, "unique"),
        ({"scorers": [{"type": "latency", "max_ms": 10}]}, "weight > 0"),
        ({"primary_metric": "nope"}, "primary_metric"),
        ({"repeats": 0}, "repeats"),
        ({"surprise": 1}, "surprise"),
    ],
)
def test_invalid_config_rejected(tmp_path: Path, patch: dict[str, object], message: str) -> None:
    folder = write_suite(tmp_path / "s", {**BASIC_CONFIG, **patch}, basic_cases(1))
    with pytest.raises(SuiteError, match=message):
        load_suite(folder)


def test_judge_requires_rubric(tmp_path: Path) -> None:
    config = {**BASIC_CONFIG, "judge": {"model": "openai/x", "path": "reply"}}
    folder = write_suite(tmp_path / "s", config, basic_cases(1))
    with pytest.raises(SuiteError, match="rubric"):
        load_suite(folder)


def test_score_repeat_weights_and_required(tmp_path: Path) -> None:
    config = {
        "name": "s",
        "version": 1,
        "pass_threshold": 0.9,
        "scorers": [
            {"type": "json_fields", "weight": 3, "fields": {"label": {}}},
            {"type": "contains", "name": "polite", "path": "reply", "values": ["please"]},
            {"type": "not_contains", "required": True, "path": "reply", "values": ["PIN"]},
            {"type": "latency", "max_ms": 10},
        ],
    }
    suite = load_suite(write_suite(tmp_path / "s", config, basic_cases(1)))
    case = suite.cases[0]
    meta = ResponseMeta(latency_ms=50)

    _, good = score_repeat(suite.config, case, {"label": "no", "reply": "please wait"}, meta)
    assert good.overall == pytest.approx(1.0)  # latency has weight 0: reported, not scored
    assert good.passed
    scores, _ = score_repeat(suite.config, case, {"label": "no", "reply": "please wait"}, meta)
    assert not scores["latency"].passed

    _, impolite = score_repeat(suite.config, case, {"label": "no", "reply": "wait"}, meta)
    assert impolite.overall == pytest.approx(4 / 5)  # 3 + 0 + 1 of weight 5
    assert not impolite.passed

    _, leaks = score_repeat(suite.config, case, {"label": "no", "reply": "please send PIN"}, meta)
    assert leaks.required_failed == ["not_contains"]
    assert not leaks.passed


def test_demo_suite_loads() -> None:
    folder = Path(__file__).resolve().parents[1] / "suites" / "banking77-intents"
    if not folder.exists():
        pytest.skip("demo suite not built yet")
    suite = load_suite(folder)
    assert len(suite.cases) == 50
    assert sum(c.critical for c in suite.cases) == 10
    labels = {json.dumps(c.expected, sort_keys=True) for c in suite.cases}
    assert len(labels) == 10
