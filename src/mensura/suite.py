"""Suites: a versioned folder with ``suite.yaml`` and ``cases.jsonl`` (ADR 0003).

The loader validates everything it can up front, so a broken suite fails before any
model is called, and computes the suite hash used to pair runs.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from mensura.scorers.base import MISSING, get_path
from mensura.scorers.library import JsonFieldsScorer, RetrievalScorer, ScorerConfig

SUITE_FILE = "suite.yaml"
CASES_FILE = "cases.jsonl"
RUBRIC_FILE = "rubric.md"
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,127}$")


class SuiteError(ValueError):
    """The suite files are invalid. Message names the file and line."""


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    input: Any
    expected: Any
    tags: list[str] = Field(default_factory=list)
    critical: bool = False

    @field_validator("id")
    @classmethod
    def _id_format(cls, value: str) -> str:
        if not _ID_RE.match(value):
            raise ValueError("id must be 1-128 chars of letters, digits, '_', '.', '-'")
        return value


class JudgeSettings(BaseModel):
    """LLM judge settings for a suite.

    ``kind: rubric`` scores the output 1-5 against ``rubric.md``. ``kind: faithfulness``
    (ADR 0017) checks that each claim in the output is supported by the retrieved context
    found at ``context_path``.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    model: str
    kind: Literal["rubric", "faithfulness"] = "rubric"
    path: str | None = None
    weight: float = Field(default=1.0, ge=0.0)
    rubric_id: str = "default"
    pass_score: int = Field(default=4, ge=1, le=5)
    context_path: str | None = None
    context_text_key: str = "text"
    max_context_chars: int = Field(default=12_000, ge=500, le=200_000)
    min_supported: float = Field(default=1.0, gt=0.0, le=1.0)

    @model_validator(mode="after")
    def _faithfulness_needs_context(self) -> JudgeSettings:
        if self.kind == "faithfulness" and not self.context_path:
            raise ValueError("a faithfulness judge needs context_path (where the context is)")
        if self.kind == "rubric" and self.context_path:
            raise ValueError("context_path is only used by a faithfulness judge")
        return self


class SuiteConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    version: int | str
    description: str = ""
    primary_metric: str = "score"
    pass_threshold: float = Field(default=1.0, gt=0.0, le=1.0)
    repeats: int = Field(default=3, ge=1, le=20)
    scorers: list[ScorerConfig]
    judge: JudgeSettings | None = None

    @model_validator(mode="after")
    def _check_scorers(self) -> SuiteConfig:
        labels = [s.label for s in self.scorers]
        if self.judge is not None:
            labels.append("judge")
        dupes = sorted({x for x in labels if labels.count(x) > 1})
        if dupes:
            raise ValueError(f"scorer names must be unique; give a 'name' to: {dupes}")
        weighted = [s for s in self.scorers if s.weight > 0]
        if not weighted and (self.judge is None or self.judge.weight == 0):
            raise ValueError("at least one scorer needs weight > 0")
        if self.primary_metric != "score" and self.primary_metric not in labels:
            raise ValueError(
                f"primary_metric {self.primary_metric!r} is not 'score' or a scorer name"
            )
        return self


class Suite(BaseModel):
    model_config = ConfigDict(frozen=True)

    path: str
    config: SuiteConfig
    cases: list[Case]
    suite_hash: str
    rubric: str | None = None

    @property
    def name(self) -> str:
        return self.config.name

    def case(self, case_id: str) -> Case:
        for case in self.cases:
            if case.id == case_id:
                return case
        raise KeyError(case_id)


def suite_hash(folder: Path) -> str:
    """SHA-256 over the suite files that define behaviour (config, cases, rubric if any)."""
    digest = hashlib.sha256()
    for name in (SUITE_FILE, CASES_FILE, RUBRIC_FILE):
        file = folder / name
        if file.exists():
            digest.update(name.encode())
            digest.update(b"\0")
            digest.update(file.read_bytes())
            digest.update(b"\0")
    return digest.hexdigest()


def _format_validation(error: ValidationError) -> str:
    parts = []
    for err in error.errors():
        loc = ".".join(str(x) for x in err["loc"])
        parts.append(f"{loc}: {err['msg']}" if loc else err["msg"])
    return "; ".join(parts)


def load_suite(folder: str | Path) -> Suite:
    base = Path(folder)
    config_file, cases_file = base / SUITE_FILE, base / CASES_FILE
    if not config_file.is_file():
        raise SuiteError(f"{config_file}: not found")
    if not cases_file.is_file():
        raise SuiteError(f"{cases_file}: not found")
    try:
        raw = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise SuiteError(f"{config_file}: invalid YAML: {exc}") from exc
    try:
        config = SuiteConfig.model_validate(raw)
    except ValidationError as exc:
        raise SuiteError(f"{config_file}: {_format_validation(exc)}") from exc

    cases: list[Case] = []
    seen: dict[str, int] = {}
    for lineno, line in enumerate(cases_file.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            case = Case.model_validate(json.loads(line))
        except json.JSONDecodeError as exc:
            raise SuiteError(f"{cases_file}:{lineno}: invalid JSON: {exc.msg}") from exc
        except ValidationError as exc:
            raise SuiteError(f"{cases_file}:{lineno}: {_format_validation(exc)}") from exc
        if case.id in seen:
            raise SuiteError(
                f"{cases_file}:{lineno}: duplicate case id {case.id!r} "
                f"(first on line {seen[case.id]})"
            )
        seen[case.id] = lineno
        _check_expected(config, case, f"{cases_file}:{lineno}")
        cases.append(case)
    if not cases:
        raise SuiteError(f"{cases_file}: no cases")
    rubric_file = base / RUBRIC_FILE
    rubric = rubric_file.read_text(encoding="utf-8") if rubric_file.exists() else None
    if config.judge is not None and rubric is None:
        raise SuiteError(f"{rubric_file}: the suite uses a judge, so it needs a rubric")
    return Suite(
        path=str(base), config=config, cases=cases, suite_hash=suite_hash(base), rubric=rubric
    )


def _check_expected(config: SuiteConfig, case: Case, where: str) -> None:
    """Fail at load time when a case lacks an expected field a scorer will compare against."""
    for scorer in config.scorers:
        if isinstance(scorer, RetrievalScorer) and not scorer.relevant(case.expected):
            raise SuiteError(
                f"{where}: expected has no ids to retrieve for scorer {scorer.label!r} "
                "(a non-empty list is needed)"
            )
        if isinstance(scorer, JsonFieldsScorer):
            base = get_path(
                case.expected,
                scorer.expected_path if scorer.expected_path is not None else scorer.path,
            )
            for field, spec in scorer.fields.items():
                if get_path(base, spec.expected_path or field) is MISSING:
                    raise SuiteError(
                        f"{where}: expected has no field {field!r} "
                        f"needed by scorer {scorer.label!r}"
                    )
