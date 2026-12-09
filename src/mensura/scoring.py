"""Turn scorer results into one score per repeat (see TSD "How scoring and the gate work").

Scoring is split in two so a stored run can be re-combined later: ``evaluate`` runs the
scorers once at run time; ``combine`` weights the stored results at compare time, when the
judge's calibration status is known (ADR 0005).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from mensura.scorers.base import ResponseMeta, ScoreResult
from mensura.suite import Case, SuiteConfig

JUDGE = "judge"


class RepeatScore(BaseModel):
    model_config = ConfigDict(frozen=True)

    overall: float
    passed: bool
    required_failed: list[str]


def evaluate(
    config: SuiteConfig, case: Case, output: Any, meta: ResponseMeta
) -> dict[str, ScoreResult]:
    """Run every non-judge scorer on one output."""
    return {scorer.label: scorer.score(output, case.expected, meta) for scorer in config.scorers}


def weights(config: SuiteConfig, use_judge: bool) -> dict[str, float]:
    result = {scorer.label: scorer.weight for scorer in config.scorers}
    if config.judge is not None:
        result[JUDGE] = config.judge.weight if use_judge else 0.0
    return result


def has_trusted_metric(config: SuiteConfig, use_judge: bool) -> bool:
    """False when only an untrusted judge carries weight (ADR 0013)."""
    return any(w > 0 for w in weights(config, use_judge).values())


def combine(config: SuiteConfig, results: dict[str, ScoreResult], use_judge: bool) -> RepeatScore:
    """Weighted mean of scorers with weight > 0; passing needs the threshold and required checks."""
    w = weights(config, use_judge)
    missing = [name for name, weight in w.items() if weight > 0 and name not in results]
    if missing:
        raise ValueError(f"missing scores for {missing}")
    total = sum(x for x in w.values() if x > 0)
    if total == 0:
        raise ValueError("no trusted scorer with weight > 0 (ADR 0013)")
    overall = sum(results[name].score * x for name, x in w.items() if x > 0) / total
    required_failed = [
        s.label for s in config.scorers if s.required and not results[s.label].passed
    ]
    passed = overall >= config.pass_threshold - 1e-9 and not required_failed
    return RepeatScore(overall=overall, passed=passed, required_failed=required_failed)


def metric_value(config: SuiteConfig, results: dict[str, ScoreResult], use_judge: bool) -> float:
    """The primary metric for one repeat: the combined score or a named scorer's score."""
    if config.primary_metric == "score":
        return combine(config, results, use_judge).overall
    return results[config.primary_metric].score


def score_repeat(
    config: SuiteConfig,
    case: Case,
    output: Any,
    meta: ResponseMeta,
    judge: ScoreResult | None = None,
    use_judge: bool = True,
) -> tuple[dict[str, ScoreResult], RepeatScore]:
    """Convenience for tests: evaluate and combine in one step."""
    results = evaluate(config, case, output, meta)
    if judge is not None:
        results[JUDGE] = judge
    return results, combine(config, results, use_judge and judge is not None)
