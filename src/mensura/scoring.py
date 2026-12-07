"""Combine scorer results into one score per repeat (see TSD "How scoring and the gate work")."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from mensura.scorers.base import ResponseMeta, ScoreResult
from mensura.suite import Case, SuiteConfig

JUDGE = "judge"


class RepeatScore(BaseModel):
    model_config = ConfigDict(frozen=True)

    scores: dict[str, ScoreResult]
    overall: float
    passed: bool
    required_failed: list[str]


def score_repeat(
    config: SuiteConfig,
    case: Case,
    output: Any,
    meta: ResponseMeta,
    judge: ScoreResult | None = None,
    use_judge: bool = True,
) -> RepeatScore:
    """Score one output.

    ``overall`` is the weighted mean of scorers with weight > 0. When ``use_judge`` is false
    (judge uncalibrated, ADR 0005) the judge is reported but left out and weights re-normalize.
    A repeat passes when ``overall >= pass_threshold`` and every required scorer passed.
    """
    results: dict[str, ScoreResult] = {}
    weights: dict[str, float] = {}
    required_failed: list[str] = []
    for scorer in config.scorers:
        result = scorer.score(output, case.expected, meta)
        results[scorer.label] = result
        weights[scorer.label] = scorer.weight
        if scorer.required and not result.passed:
            required_failed.append(scorer.label)
    if judge is not None and config.judge is not None:
        results[JUDGE] = judge
        weights[JUDGE] = config.judge.weight if use_judge else 0.0

    total = sum(w for w in weights.values() if w > 0)
    if total == 0:
        raise ValueError("no trusted scorer with weight > 0 (ADR 0013)")
    overall = sum(results[name].score * w for name, w in weights.items() if w > 0) / total
    passed = overall >= config.pass_threshold - 1e-12 and not required_failed
    return RepeatScore(
        scores=results, overall=overall, passed=passed, required_failed=required_failed
    )


def metric_value(config: SuiteConfig, repeat: RepeatScore) -> float:
    """The primary metric for one repeat: ``overall`` or a named scorer's score."""
    if config.primary_metric == "score":
        return repeat.overall
    return repeat.scores[config.primary_metric].score
