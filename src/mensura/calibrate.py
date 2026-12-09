"""Judge calibration against human labels (ADR 0005): agreement, Cohen's kappa, confusion table.

Labels live in ``labels/<suite>/<rubric_id>.jsonl``, one line per label, and carry a snapshot of
the output that was labelled, so calibration needs no local run files and can be re-run in CI.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from mensura.runs import time_id, write_json_atomic

Binary = Literal["pass", "fail"]


class Label(BaseModel):
    """One human judgement of one output. Exactly one of ``verdict`` or ``score`` is set."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    label_id: str = Field(min_length=1)
    suite: str
    rubric: str
    case_id: str
    run_id: str = ""
    repeat: int = 0
    output: Any
    labeller: str = Field(min_length=1)
    verdict: Binary | None = None
    score: int | None = Field(default=None, ge=1, le=5)
    note: str = Field(default="", max_length=1000)
    created_at: str = ""

    @model_validator(mode="after")
    def _one_kind(self) -> Label:
        if (self.verdict is None) == (self.score is None):
            raise ValueError("set exactly one of verdict or score")
        return self

    def binary(self, pass_score: int) -> Binary:
        if self.verdict is not None:
            return self.verdict
        assert self.score is not None
        return "pass" if self.score >= pass_score else "fail"

    def content_key(self) -> str:
        return json.dumps(
            self.model_dump(exclude={"label_id", "created_at"}), sort_keys=True, default=str
        )


def labels_path(labels_dir: str | Path, suite: str, rubric: str) -> Path:
    return Path(labels_dir) / suite / f"{rubric}.jsonl"


def read_labels(path: str | Path) -> list[Label]:
    """Read a labels file. A later line with the same ``label_id`` would be a conflict; reject it."""
    file = Path(path)
    if not file.is_file():
        return []
    labels: dict[str, Label] = {}
    for lineno, line in enumerate(file.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        label = Label.model_validate_json(line)
        if label.label_id in labels and labels[label.label_id].content_key() != label.content_key():
            raise ValueError(
                f"{file}:{lineno}: label_id {label.label_id!r} repeated with different content"
            )
        labels[label.label_id] = label
    return list(labels.values())


def append_label(path: str | Path, label: Label) -> bool:
    """Append one label. Idempotent: returns False when the same label is already stored.

    Raises ``ValueError`` when the id exists with different content (HTTP 409 in the API).
    """
    file = Path(path)
    for existing in read_labels(file):
        if existing.label_id == label.label_id:
            if existing.content_key() != label.content_key():
                raise ValueError(f"label {label.label_id!r} already exists with different content")
            return False
    file.parent.mkdir(parents=True, exist_ok=True)
    stamped = (
        label
        if label.created_at
        else label.model_copy(
            update={"created_at": datetime.now(UTC).isoformat(timespec="seconds")}
        )
    )
    with file.open("a", encoding="utf-8") as fh:
        fh.write(stamped.model_dump_json() + "\n")
    return True


CSV_COLUMNS = [
    "label_id",
    "suite",
    "rubric",
    "case_id",
    "run_id",
    "repeat",
    "output",
    "labeller",
    "verdict",
    "score",
    "note",
]


def read_labels_csv(path: str | Path) -> list[Label]:
    """CSV import with the same columns as the JSONL file; ``output`` is JSON text."""
    labels = []
    with Path(path).open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            output_text = row.get("output", "")
            try:
                output = json.loads(output_text)
            except json.JSONDecodeError:
                output = output_text
            labels.append(
                Label(
                    label_id=row["label_id"],
                    suite=row["suite"],
                    rubric=row["rubric"],
                    case_id=row["case_id"],
                    run_id=row.get("run_id", ""),
                    repeat=int(row.get("repeat") or 0),
                    output=output,
                    labeller=row["labeller"],
                    verdict=(row.get("verdict") or None),  # type: ignore[arg-type]
                    score=int(row["score"]) if row.get("score") else None,
                    note=row.get("note", ""),
                )
            )
    return labels


# --- agreement statistics ----------------------------------------------------------------


class Agreement(BaseModel):
    n: int
    agreement: float
    kappa: float | None
    """None when chance agreement is 1 (every label in one class): kappa is undefined."""
    confusion: dict[str, dict[str, int]]
    """confusion[human][judge] = count."""


def cohen_kappa(human: Sequence[str], judge: Sequence[str], categories: Sequence[str]) -> Agreement:
    """Unweighted Cohen's kappa: agreement corrected for the agreement expected by chance."""
    if len(human) != len(judge) or not human:
        raise ValueError("need two equally long, non-empty label lists")
    n = len(human)
    confusion = {h: {j: 0 for j in categories} for h in categories}
    for h, j in zip(human, judge, strict=True):
        confusion[h][j] += 1
    observed = sum(confusion[c][c] for c in categories) / n
    expected = sum(
        (sum(confusion[c].values()) / n) * (sum(confusion[h][c] for h in categories) / n)
        for c in categories
    )
    kappa = None if expected >= 1.0 else (observed - expected) / (1 - expected)
    return Agreement(n=n, agreement=observed, kappa=kappa, confusion=confusion)


def weighted_kappa(
    human: Sequence[int], judge: Sequence[int], levels: Sequence[int] = (1, 2, 3, 4, 5)
) -> float | None:
    """Linear-weighted kappa for ordinal 1-5 scores (shown for information, not gated)."""
    k = len(levels)
    index = {v: i for i, v in enumerate(levels)}
    n = len(human)
    if n == 0:
        return None
    observed = [[0.0] * k for _ in range(k)]
    for h, j in zip(human, judge, strict=True):
        observed[index[h]][index[j]] += 1 / n
    rows = [sum(r) for r in observed]
    cols = [sum(observed[i][j] for i in range(k)) for j in range(k)]
    weight = [[abs(i - j) / (k - 1) for j in range(k)] for i in range(k)]
    disagreement_obs = sum(weight[i][j] * observed[i][j] for i in range(k) for j in range(k))
    disagreement_exp = sum(weight[i][j] * rows[i] * cols[j] for i in range(k) for j in range(k))
    return None if disagreement_exp == 0 else 1 - disagreement_obs / disagreement_exp


class CalibrationRecord(BaseModel):
    """Committed under ``records/calibration/<suite>/`` so CI can read it."""

    calibration_id: str
    created_at: str
    suite_name: str
    suite_hash: str
    rubric_id: str
    rubric_hash: str
    judge_model: str
    pass_score: int
    label_count: int
    labellers: list[str]
    agreement: float
    kappa: float | None
    weighted_kappa: float | None
    confusion: dict[str, dict[str, int]]
    min_agreement: float
    min_kappa: float
    min_labels: int
    passed: bool
    explanation: str
    disagreements: list[dict[str, Any]]


def evaluate_calibration(
    *,
    human: list[Binary],
    judge: list[Binary],
    human_scores: list[int] | None,
    judge_scores: list[int] | None,
    min_agreement: float,
    min_kappa: float,
    min_labels: int,
) -> tuple[Agreement, float | None, bool, str]:
    stats = cohen_kappa(human, judge, ["pass", "fail"])
    wk = weighted_kappa(human_scores, judge_scores) if human_scores and judge_scores else None
    problems = []
    if stats.n < min_labels:
        problems.append(f"only {stats.n} labels (need {min_labels})")
    if stats.agreement < min_agreement:
        problems.append(f"agreement {stats.agreement:.0%} is below {min_agreement:.0%}")
    if stats.kappa is None:
        problems.append(
            "kappa is undefined because every label is in one class; label a mix of good and bad outputs"
        )
    elif stats.kappa < min_kappa:
        problems.append(f"kappa {stats.kappa:.2f} is below {min_kappa:.2f}")
    passed = not problems
    explanation = (
        f"Judge agrees with people on {stats.agreement:.0%} of {stats.n} labels (kappa {stats.kappa:.2f})."
        if passed and stats.kappa is not None
        else "Not trusted: " + "; ".join(problems) + "."
    )
    return stats, wk, passed, explanation


def write_calibration(records_dir: str | Path, record: CalibrationRecord) -> Path:
    path = Path(records_dir) / "calibration" / record.suite_name / f"{record.calibration_id}.json"
    write_json_atomic(path, record.model_dump(mode="json"))
    return path


def list_calibrations(records_dir: str | Path, suite_name: str) -> list[CalibrationRecord]:
    folder = Path(records_dir) / "calibration" / suite_name
    if not folder.is_dir():
        return []
    records = [
        CalibrationRecord.model_validate_json(p.read_text(encoding="utf-8"))
        for p in folder.glob("*.json")
    ]
    return sorted(records, key=lambda r: r.created_at)


def new_calibration_id() -> str:
    return "cal-" + time_id()
