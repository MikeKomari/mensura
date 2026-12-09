"""Calibration maths on hand-built label sets with known answers (TSD test plan)."""

from pathlib import Path

import pytest

from mensura.calibrate import (
    Label,
    append_label,
    cohen_kappa,
    evaluate_calibration,
    read_labels,
    read_labels_csv,
    weighted_kappa,
)


def _pairs(pp: int, pf: int, fp: int, ff: int) -> tuple[list[str], list[str]]:
    human = ["pass"] * (pp + pf) + ["fail"] * (fp + ff)
    judge = ["pass"] * pp + ["fail"] * pf + ["pass"] * fp + ["fail"] * ff
    return human, judge


def test_kappa_textbook_example() -> None:
    # 50 items: observed agreement 35/50 = 0.70, chance agreement 0.5*0.6 + 0.5*0.4 = 0.50,
    # kappa = (0.70 - 0.50) / (1 - 0.50) = 0.40.
    human, judge = _pairs(pp=20, pf=5, fp=10, ff=15)
    result = cohen_kappa(human, judge, ["pass", "fail"])
    assert result.n == 50
    assert result.agreement == pytest.approx(0.70)
    assert result.kappa == pytest.approx(0.40)
    assert result.confusion == {"pass": {"pass": 20, "fail": 5}, "fail": {"pass": 10, "fail": 15}}


def test_kappa_perfect_and_chance() -> None:
    human, judge = _pairs(pp=30, pf=0, fp=0, ff=20)
    assert cohen_kappa(human, judge, ["pass", "fail"]).kappa == pytest.approx(1.0)
    # Judge says pass to everything: 60% agreement looks fine, kappa shows it is worthless.
    human, judge = _pairs(pp=30, pf=0, fp=20, ff=0)
    result = cohen_kappa(human, judge, ["pass", "fail"])
    assert result.agreement == pytest.approx(0.60)
    assert result.kappa == pytest.approx(0.0)


def test_kappa_undefined_when_one_class() -> None:
    human, judge = _pairs(pp=10, pf=0, fp=0, ff=0)
    assert cohen_kappa(human, judge, ["pass", "fail"]).kappa is None


def test_kappa_rejects_mismatched_lists() -> None:
    with pytest.raises(ValueError):
        cohen_kappa(["pass"], [], ["pass", "fail"])


def test_weighted_kappa_known_values() -> None:
    assert weighted_kappa([1, 2, 3, 4, 5], [1, 2, 3, 4, 5]) == pytest.approx(1.0)
    # Opposite extremes: observed disagreement 1, expected 0.5, kappa = 1 - 1/0.5 = -1.
    assert weighted_kappa([1, 5], [5, 1]) == pytest.approx(-1.0)
    assert weighted_kappa([3, 3], [3, 3]) is None


def test_evaluate_calibration_thresholds() -> None:
    human, judge = _pairs(pp=25, pf=2, fp=3, ff=20)  # 90% agreement, kappa about 0.80
    stats, _, passed, text = evaluate_calibration(
        human=human,
        judge=judge,
        human_scores=None,
        judge_scores=None,  # type: ignore[arg-type]
        min_agreement=0.8,
        min_kappa=0.6,
        min_labels=50,
    )
    assert passed and stats.agreement == pytest.approx(0.90)
    assert "90%" in text

    human, judge = _pairs(pp=30, pf=0, fp=20, ff=0)  # 60% agreement, kappa 0
    _, _, passed, text = evaluate_calibration(
        human=human,
        judge=judge,
        human_scores=None,
        judge_scores=None,  # type: ignore[arg-type]
        min_agreement=0.8,
        min_kappa=0.6,
        min_labels=50,
    )
    assert not passed
    assert "agreement 60% is below 80%" in text and "kappa 0.00 is below 0.60" in text

    human, judge = _pairs(pp=5, pf=0, fp=0, ff=5)
    _, _, passed, text = evaluate_calibration(
        human=human,
        judge=judge,
        human_scores=None,
        judge_scores=None,  # type: ignore[arg-type]
        min_agreement=0.8,
        min_kappa=0.6,
        min_labels=50,
    )
    assert not passed and "only 10 labels" in text


def _label(i: int, **kw: object) -> Label:
    base: dict[str, object] = {
        "label_id": f"l{i}",
        "suite": "s",
        "rubric": "default",
        "case_id": f"c{i}",
        "output": {"reply": "hi"},
        "labeller": "ana",
        "verdict": "pass",
    }
    base.update(kw)
    return Label.model_validate(base)


def test_label_needs_exactly_one_of_verdict_or_score() -> None:
    with pytest.raises(ValueError):
        _label(1, score=4)
    with pytest.raises(ValueError):
        _label(1, verdict=None)
    assert _label(1, verdict=None, score=4).binary(pass_score=4) == "pass"
    assert _label(1, verdict=None, score=3).binary(pass_score=4) == "fail"


def test_append_label_is_idempotent_and_detects_conflicts(tmp_path: Path) -> None:
    path = tmp_path / "labels.jsonl"
    assert append_label(path, _label(1)) is True
    assert append_label(path, _label(1)) is False  # retried save: stored once
    assert len(read_labels(path)) == 1
    with pytest.raises(ValueError, match="different content"):
        append_label(path, _label(1, verdict="fail"))


def test_csv_import(tmp_path: Path) -> None:
    path = tmp_path / "labels.csv"
    path.write_text(
        "label_id,suite,rubric,case_id,run_id,repeat,output,labeller,verdict,score,note\n"
        'l1,s,default,c1,r1,0,"{""reply"": ""hi""}",ana,pass,,\n'
        "l2,s,default,c2,r1,0,plain text,ana,,2,too vague\n",
        encoding="utf-8",
    )
    labels = read_labels_csv(path)
    assert labels[0].output == {"reply": "hi"} and labels[0].verdict == "pass"
    assert labels[1].output == "plain text" and labels[1].score == 2
