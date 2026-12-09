"""Build the judge function the runner calls for each repeat."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mensura.cache import ResponseCache
from mensura.judge.core import Judge
from mensura.providers.nous import NousProvider
from mensura.runner import JudgeFn, JudgeOutcome
from mensura.suite import Case, Suite


def build_judge(suite: Suite, state_dir: Path, provider: Any | None = None) -> Judge:
    if suite.config.judge is None or suite.rubric is None:
        raise ValueError(f"suite {suite.name!r} has no judge configured")
    cache = ResponseCache(state_dir / "judge-cache.sqlite")
    return Judge(suite.config.judge, suite.rubric, provider or NousProvider(), cache)


def make_judge(suite: Suite, state_dir: Path, *, use_cache: bool) -> tuple[JudgeFn, str, str]:
    """Return (judge function, judge model, rubric hash) for ``execute_run``.

    The judge cache is separate from the target cache and is used even when the target is
    re-run fresh: judging the same text twice at temperature 0 is wasted money, not new data.
    """
    judge = build_judge(suite, state_dir)

    async def judge_fn(case: Case, output: object) -> JudgeOutcome:
        result = await judge.score(case, output, use_cache=True)
        return JudgeOutcome(result=result.result, cost_usd=result.cost_usd, fresh=result.fresh)

    assert suite.config.judge is not None
    return judge_fn, suite.config.judge.model, judge.rubric_hash
