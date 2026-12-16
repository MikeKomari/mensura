"""Non-judge scorers. Each scorer is a pydantic config with a ``score`` method.

A scorer reads ``path`` from the output (and ``expected_path`` from the case's expected value,
defaulting to ``path``) and returns a ``ScoreResult`` in [0, 1]. Malformed output is target
behaviour, so it scores 0; malformed configuration is rejected when the suite loads.
"""

from __future__ import annotations

import json
import re
from typing import Annotated, Any, Literal

import jsonschema
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from mensura.scorers import normalize
from mensura.scorers.base import MISSING, ResponseMeta, ScoreResult, get_path, values_equal

NormalizerName = Literal[
    "strip",
    "collapse_whitespace",
    "casefold",
    "unicode",
    "strip_accents",
    "number",
    "number_id",
    "currency_id",
    "date",
]

_DEFAULT_TEXT_NORMALIZERS: tuple[NormalizerName, ...] = (
    "unicode",
    "collapse_whitespace",
    "casefold",
)
_DEFAULT_NUMBER_NORMALIZERS: tuple[NormalizerName, ...] = ("number",)


def _ok(passed: bool, detail: str = "") -> ScoreResult:
    return ScoreResult(score=1.0 if passed else 0.0, passed=passed, detail=detail)


def _compile_or_raise(pattern: str) -> None:
    try:
        re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"invalid regex {pattern!r}: {exc}") from exc


def _short(value: Any, limit: int = 80) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[: limit - 1] + "…"


class ScorerBase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    type: str
    name: str | None = None
    weight: float = Field(default=1.0, ge=0.0)
    required: bool = False
    path: str | None = None
    expected_path: str | None = None

    @property
    def label(self) -> str:
        return self.name or self.type

    def _actual(self, output: Any) -> Any:
        return get_path(output, self.path)

    def _expected(self, expected: Any) -> Any:
        return get_path(
            expected, self.expected_path if self.expected_path is not None else self.path
        )


class ExactScorer(ScorerBase):
    type: Literal["exact"] = "exact"

    def score(self, output: Any, expected: Any, meta: ResponseMeta) -> ScoreResult:
        actual, want = self._actual(output), self._expected(expected)
        if actual is MISSING:
            return _ok(False, "output field missing")
        return _ok(values_equal(actual, want), f"got {_short(actual)}, expected {_short(want)}")


class NormalizedScorer(ScorerBase):
    type: Literal["normalized"] = "normalized"
    normalize: list[NormalizerName] = Field(default_factory=lambda: list(_DEFAULT_TEXT_NORMALIZERS))

    def score(self, output: Any, expected: Any, meta: ResponseMeta) -> ScoreResult:
        actual, want = self._actual(output), self._expected(expected)
        if actual is MISSING:
            return _ok(False, "output field missing")
        try:
            got = normalize.apply(list(self.normalize), actual)
        except normalize.NormalizeError as exc:
            return _ok(False, f"could not normalize output: {exc}")
        exp = normalize.apply(list(self.normalize), want)
        return _ok(got == exp, f"got {_short(got)}, expected {_short(exp)}")


class FieldSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    weight: float = Field(default=1.0, gt=0.0)
    normalize: list[NormalizerName] = Field(default_factory=list)
    tolerance: float | None = Field(default=None, ge=0.0)
    rel_tolerance: float | None = Field(default=None, ge=0.0)
    expected_path: str | None = None


class JsonFieldsScorer(ScorerBase):
    """Weighted share of fields that match. ``passed`` only when every field matches."""

    type: Literal["json_fields"] = "json_fields"
    fields: dict[str, FieldSpec]

    @field_validator("fields")
    @classmethod
    def _not_empty(cls, value: dict[str, FieldSpec]) -> dict[str, FieldSpec]:
        if not value:
            raise ValueError("json_fields needs at least one field")
        return value

    def score(self, output: Any, expected: Any, meta: ResponseMeta) -> ScoreResult:
        base_out, base_exp = self._actual(output), self._expected(expected)
        if isinstance(base_out, str):
            try:
                base_out = json.loads(base_out)
            except json.JSONDecodeError:
                return _ok(False, "output is not JSON")
        total = sum(spec.weight for spec in self.fields.values())
        matched = 0.0
        misses: list[str] = []
        for field, spec in self.fields.items():
            actual = get_path(base_out, field)
            want = get_path(base_exp, spec.expected_path or field)
            if want is MISSING:
                raise ValueError(f"expected value has no field {field!r}")
            if actual is MISSING:
                misses.append(f"{field}: missing")
                continue
            try:
                got = normalize.apply(list(spec.normalize), actual)
            except normalize.NormalizeError as exc:
                misses.append(f"{field}: {exc}")
                continue
            exp = normalize.apply(list(spec.normalize), want)
            if values_equal(got, exp, spec.tolerance, spec.rel_tolerance):
                matched += spec.weight
            else:
                misses.append(f"{field}: got {_short(got, 40)}, expected {_short(exp, 40)}")
        value = matched / total
        detail = "all fields match" if not misses else "; ".join(misses)
        return ScoreResult(score=value, passed=not misses, detail=detail)


class NumericScorer(ScorerBase):
    type: Literal["numeric"] = "numeric"
    tolerance: float | None = Field(default=None, ge=0.0)
    rel_tolerance: float | None = Field(default=None, ge=0.0)
    normalize: list[NormalizerName] = Field(
        default_factory=lambda: list(_DEFAULT_NUMBER_NORMALIZERS)
    )

    def score(self, output: Any, expected: Any, meta: ResponseMeta) -> ScoreResult:
        actual, want = self._actual(output), self._expected(expected)
        if actual is MISSING:
            return _ok(False, "output field missing")
        try:
            got = normalize.apply(list(self.normalize), actual)
        except normalize.NormalizeError as exc:
            return _ok(False, f"not a number: {exc}")
        exp = normalize.apply(list(self.normalize), want)
        return _ok(
            values_equal(got, exp, self.tolerance, self.rel_tolerance), f"got {got}, expected {exp}"
        )


def _text(value: Any) -> str | None:
    if value is MISSING or value is None:
        return None
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


class RegexScorer(ScorerBase):
    """Passes when the pattern is found in the output text (``re.search``)."""

    type: Literal["regex"] = "regex"
    pattern: str
    ignore_case: bool = False

    @field_validator("pattern")
    @classmethod
    def _compiles(cls, value: str) -> str:
        _compile_or_raise(value)
        return value

    def score(self, output: Any, expected: Any, meta: ResponseMeta) -> ScoreResult:
        text = _text(self._actual(output))
        if text is None:
            return _ok(False, "output field missing")
        flags = re.IGNORECASE if self.ignore_case else 0
        return _ok(re.search(self.pattern, text, flags) is not None, f"pattern {self.pattern!r}")


class ContainsScorer(ScorerBase):
    """Passes when the output contains the given values (or the expected value, if none given)."""

    type: Literal["contains"] = "contains"
    values: list[str] | None = None
    mode: Literal["all", "any"] = "all"
    ignore_case: bool = True

    def score(self, output: Any, expected: Any, meta: ResponseMeta) -> ScoreResult:
        text = _text(self._actual(output))
        if text is None:
            return _ok(False, "output field missing")
        needles = self.values
        if needles is None:
            want = self._expected(expected)
            needles = want if isinstance(want, list) else [str(want)]
        hay = text.casefold() if self.ignore_case else text
        found = [n for n in needles if (n.casefold() if self.ignore_case else n) in hay]
        missing = [n for n in needles if n not in found]
        passed = bool(found) if self.mode == "any" else not missing
        if self.mode == "any":
            share = 1.0 if passed else 0.0
        else:
            share = len(found) / len(needles) if needles else 1.0
        detail = "found all" if not missing else f"missing {missing}"
        return ScoreResult(score=share, passed=passed, detail=detail)


class NotContainsScorer(ScorerBase):
    """Passes when none of the values (or regex patterns) appear in the output."""

    type: Literal["not_contains"] = "not_contains"
    values: list[str]
    regex: bool = False
    ignore_case: bool = True

    @model_validator(mode="after")
    def _patterns_compile(self) -> NotContainsScorer:
        if self.regex:
            for pattern in self.values:
                _compile_or_raise(pattern)
        return self

    def score(self, output: Any, expected: Any, meta: ResponseMeta) -> ScoreResult:
        text = _text(self._actual(output))
        if text is None:
            return _ok(True, "output field missing; nothing forbidden present")
        flags = re.IGNORECASE if self.ignore_case else 0
        if self.regex:
            hits = [p for p in self.values if re.search(p, text, flags)]
        else:
            hay = text.casefold() if self.ignore_case else text
            hits = [v for v in self.values if (v.casefold() if self.ignore_case else v) in hay]
        return _ok(not hits, "none found" if not hits else f"found forbidden {hits}")


class SchemaScorer(ScorerBase):
    """Passes when the output is valid against a JSON Schema (draft 2020-12)."""

    type: Literal["schema"] = "schema"
    json_schema: dict[str, Any] = Field(alias="schema")

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    @field_validator("json_schema")
    @classmethod
    def _valid_schema(cls, value: dict[str, Any]) -> dict[str, Any]:
        try:
            jsonschema.Draft202012Validator.check_schema(value)
        except jsonschema.SchemaError as exc:
            raise ValueError(f"invalid JSON Schema: {exc.message}") from exc
        return value

    def score(self, output: Any, expected: Any, meta: ResponseMeta) -> ScoreResult:
        actual = self._actual(output)
        if actual is MISSING:
            return _ok(False, "output field missing")
        validator = jsonschema.Draft202012Validator(self.json_schema)
        errors = sorted(validator.iter_errors(actual), key=lambda e: list(e.path))
        if not errors:
            return _ok(True, "valid")
        first = errors[0]
        where = "/".join(str(p) for p in first.path) or "(root)"
        return _ok(False, f"{where}: {first.message[:120]}")


class LatencyScorer(ScorerBase):
    """Passes when the call took at most ``max_ms``. Reported only (weight 0) by default."""

    type: Literal["latency"] = "latency"
    weight: float = Field(default=0.0, ge=0.0)
    max_ms: float = Field(gt=0)

    def score(self, output: Any, expected: Any, meta: ResponseMeta) -> ScoreResult:
        if meta.latency_ms is None:
            return _ok(False, "latency not measured")
        return _ok(
            meta.latency_ms <= self.max_ms, f"{meta.latency_ms:.0f} ms (max {self.max_ms:.0f})"
        )


class CostScorer(ScorerBase):
    """Passes when the call cost at most ``max_usd``. Unreported cost does not pass."""

    type: Literal["cost"] = "cost"
    weight: float = Field(default=0.0, ge=0.0)
    max_usd: float = Field(gt=0)

    def score(self, output: Any, expected: Any, meta: ResponseMeta) -> ScoreResult:
        if meta.cost_usd is None:
            return _ok(False, "cost not reported by the target")
        return _ok(meta.cost_usd <= self.max_usd, f"${meta.cost_usd:.6f} (max ${self.max_usd})")


def _ids(value: Any, id_key: str) -> list[str] | None:
    """Ids from a list of ids or of objects carrying ``id_key``, de-duplicated in order."""
    if not isinstance(value, list):
        return None
    seen: list[str] = []
    for item in value:
        raw = item.get(id_key) if isinstance(item, dict) else item
        if raw is None or isinstance(raw, dict | list):
            continue
        key = str(raw)
        if key not in seen:
            seen.append(key)
    return seen


class RetrievalScorer(ScorerBase):
    """Retrieval quality from document ids (ADR 0017). No model call.

    ``path`` points at what the target retrieved (ids, or objects with ``id_key``);
    ``expected_path`` at the ids the case must retrieve.
    """

    type: Literal["retrieval"] = "retrieval"
    metric: Literal["recall", "precision", "mrr", "hit"] = "recall"
    id_key: str = "id"
    k: int | None = Field(default=None, ge=1)
    min_score: float = Field(default=1.0, ge=0.0, le=1.0)

    def relevant(self, expected: Any) -> list[str] | None:
        return _ids(self._expected(expected), self.id_key)

    def score(self, output: Any, expected: Any, meta: ResponseMeta) -> ScoreResult:
        want = self.relevant(expected)
        if not want:
            raise ValueError("expected value has no ids to retrieve")
        got = _ids(self._actual(output), self.id_key)
        if got is None:
            return _ok(False, "retrieved output is missing or not a list")
        top = got[: self.k] if self.k else got
        relevant = set(want)
        hits = [x for x in top if x in relevant]
        if self.metric == "recall":
            value = len(hits) / len(relevant)
        elif self.metric == "precision":
            value = len(hits) / len(top) if top else 0.0
        elif self.metric == "mrr":
            value = next((1.0 / (i + 1) for i, x in enumerate(top) if x in relevant), 0.0)
        else:
            value = 1.0 if hits else 0.0
        missed = [x for x in want if x not in hits]
        where = f"top {self.k}" if self.k else "retrieved"
        detail = f"{self.metric} {value:.2f}: {len(hits)} of {len(relevant)} relevant in {where}"
        if missed:
            detail += f"; missed {_short(missed, 60)}"
        return ScoreResult(score=value, passed=value >= self.min_score - 1e-9, detail=detail)


PiiKind = Literal["EMAIL", "NPWP", "ACCOUNT", "NIK", "CARD", "PHONE", "PERSON"]
_DEFAULT_PII_KINDS: tuple[PiiKind, ...] = ("EMAIL", "NPWP", "ACCOUNT", "NIK", "CARD", "PHONE")


class NoPiiScorer(ScorerBase):
    """Passes when the anonymizer's detectors find no personal data in the output (R-24)."""

    type: Literal["no_pii"] = "no_pii"
    kinds: list[PiiKind] = Field(default_factory=lambda: list(_DEFAULT_PII_KINDS))

    def score(self, output: Any, expected: Any, meta: ResponseMeta) -> ScoreResult:
        from mensura.anonymize.detectors import detect

        text = _text(self._actual(output))
        if text is None:
            return _ok(True, "output field missing; no personal data present")
        found = sorted({span.kind for span in detect(text) if span.kind in self.kinds})
        return _ok(not found, "none found" if not found else f"found {', '.join(found)}")


ScorerConfig = Annotated[
    ExactScorer
    | NormalizedScorer
    | JsonFieldsScorer
    | NumericScorer
    | RegexScorer
    | ContainsScorer
    | NotContainsScorer
    | SchemaScorer
    | LatencyScorer
    | CostScorer
    | RetrievalScorer
    | NoPiiScorer,
    Field(discriminator="type"),
]
