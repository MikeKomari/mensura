"""The LLM judge: rubric prompt, structured verdict, cache, and pairwise bias controls.

Bias controls (PRD R-11):
- temperature 0 and a fixed prompt; the rubric must state that length is not quality;
- pairwise comparisons run in a random order and again swapped; disagreement counts as a tie;
- the judge's model family is recorded and compared with the target's (see ``compare``).
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from mensura.cache import ResponseCache, cache_key
from mensura.providers.base import LLMProvider, Message, ProviderError
from mensura.scorers.base import MISSING, ScoreResult, get_path
from mensura.suite import Case, JudgeSettings
from mensura.targets.runtime import TargetCallError, TargetResponse, Usage

JUDGE_PROMPT_VERSION = "judge-v1"

_POINTWISE_SYSTEM = """You are a strict, fair evaluator. Score ONE response against the rubric below.

Rules:
- Use only the rubric. Longer is not better: do not reward length, detail or politeness beyond what the rubric asks.
- Judge the response itself, not how you would have answered.
- Answer with JSON only: {{"score": <integer 1-5>, "reason": "<one or two sentences citing the rubric>"}}

RUBRIC
{rubric}"""

_PAIRWISE_SYSTEM = """You are a strict, fair evaluator. Compare two responses to the same request using the rubric below.

Rules:
- Use only the rubric. Longer is not better. The order of the responses means nothing.
- If neither is clearly better under the rubric, answer "tie".
- Answer with JSON only: {{"winner": "A" | "B" | "tie", "reason": "<one or two sentences>"}}

RUBRIC
{rubric}"""


class PointVerdict(BaseModel):
    score: int = Field(ge=1, le=5)
    reason: str = Field(min_length=1, max_length=2000)


class PairVerdict(BaseModel):
    winner: Literal["A", "B", "tie"]
    reason: str = Field(min_length=1, max_length=2000)


def rubric_hash(rubric: str) -> str:
    return hashlib.sha256((JUDGE_PROMPT_VERSION + "\0" + rubric).encode()).hexdigest()


def _render(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)


def _user_message(case_input: Any, expected: Any, response: Any) -> str:
    return (
        f"REQUEST\n{_render(case_input)}\n\nREFERENCE (what a correct answer must get right)\n"
        f"{_render(expected)}\n\nRESPONSE TO SCORE\n{_render(response)}"
    )


@dataclass(frozen=True)
class JudgeResult:
    result: ScoreResult
    cost_usd: float | None
    fresh: bool
    raw_score: int


class Judge:
    """Scores outputs with an LLM. Results are cached by (model, rubric, prompt version, content)."""

    def __init__(
        self,
        settings: JudgeSettings,
        rubric: str,
        provider: LLMProvider,
        cache: ResponseCache | None,
    ):
        if (
            "longer is not better" not in rubric.lower()
            and "length is not quality" not in rubric.lower()
        ):
            raise ValueError("the rubric must state that length is not quality (bias control)")
        self.settings = settings
        self.rubric = rubric
        self.rubric_hash = rubric_hash(rubric)
        self.provider = provider
        self.cache = cache

    def _subject(self, output: Any) -> Any:
        value = get_path(output, self.settings.path)
        return "(missing)" if value is MISSING else value

    async def _ask(
        self, system: str, user: str, key_payload: dict[str, Any], use_cache: bool
    ) -> tuple[str, float | None, bool]:
        key = cache_key(
            namespace="judge",
            name=self.settings.model,
            version=self.rubric_hash,
            fingerprint=JUDGE_PROMPT_VERSION,
            payload=key_payload,
            repeat=0,
        )
        if use_cache and self.cache is not None and (hit := self.cache.get(key)) is not None:
            return str(hit.output), hit.usage.cost_usd, False
        try:
            completion = await self.provider.complete(
                [Message("system", system), Message("user", user)],
                model=self.settings.model,
                temperature=0.0,
                max_tokens=300,
                json_mode=True,
            )
        except ProviderError as exc:
            raise TargetCallError(
                str(exc), retryable=exc.retryable, retry_after_s=exc.retry_after_s
            ) from exc
        if self.cache is not None:
            self.cache.put(
                key,
                f"judge:{self.settings.model}",
                TargetResponse(
                    output=completion.text,
                    usage=Usage(cost_usd=completion.cost_usd, model=completion.model),
                ),
            )
        return completion.text, completion.cost_usd, True

    async def score(self, case: Case, output: Any, use_cache: bool = True) -> JudgeResult:
        subject = self._subject(output)
        user = _user_message(case.input, case.expected, subject)
        system = _POINTWISE_SYSTEM.format(rubric=self.rubric)
        cost_total, fresh_any = 0.0, False
        for attempt in range(2):  # one retry on malformed output, then it is an error
            payload = {
                "mode": "point",
                "input": case.input,
                "expected": case.expected,
                "response": subject,
                "attempt": attempt,
            }
            text, cost, fresh = await self._ask(system, user, payload, use_cache)
            cost_total += cost or 0.0
            fresh_any = fresh_any or fresh
            try:
                verdict = PointVerdict.model_validate_json(text)
            except ValidationError:
                continue
            normalized = (verdict.score - 1) / 4
            passed = verdict.score >= self.settings.pass_score
            detail = f"{verdict.score}/5: {verdict.reason}"
            return JudgeResult(
                ScoreResult(score=normalized, passed=passed, detail=detail),
                cost_total,
                fresh_any,
                verdict.score,
            )
        raise TargetCallError("judge returned malformed output twice", retryable=False)

    async def compare_pair(
        self, case: Case, baseline: Any, candidate: Any, seed: int, use_cache: bool = True
    ) -> PairOutcome:
        """Judge baseline vs candidate twice, once in each order; the first order is random.

        Consistent verdicts count; inconsistent ones become a tie and are counted.
        """
        a, b = self._subject(baseline), self._subject(candidate)
        rng = random.Random(f"{seed}:{case.id}")
        first_is_baseline = rng.random() < 0.5
        orders = (
            [(a, b, "baseline"), (b, a, "candidate")]
            if first_is_baseline
            else [(b, a, "candidate"), (a, b, "baseline")]
        )
        system = _PAIRWISE_SYSTEM.format(rubric=self.rubric)
        winners: list[str] = []
        cost_total = 0.0
        for first, second, first_label in orders:
            user = (
                f"REQUEST\n{_render(case.input)}\n\nREFERENCE\n{_render(case.expected)}\n\n"
                f"RESPONSE A\n{_render(first)}\n\nRESPONSE B\n{_render(second)}"
            )
            payload = {
                "mode": "pair",
                "input": case.input,
                "expected": case.expected,
                "A": first,
                "B": second,
            }
            text, cost, _ = await self._ask(system, user, payload, use_cache)
            cost_total += cost or 0.0
            try:
                verdict = PairVerdict.model_validate_json(text)
            except ValidationError as exc:
                raise TargetCallError(
                    "judge returned malformed pairwise output", retryable=False
                ) from exc
            second_label = "candidate" if first_label == "baseline" else "baseline"
            winners.append({"A": first_label, "B": second_label, "tie": "tie"}[verdict.winner])
        consistent = winners[0] == winners[1]
        return PairOutcome(
            case_id=case.id,
            winner=winners[0] if consistent else "tie",
            consistent=consistent,
            first_shown="baseline" if first_is_baseline else "candidate",
            cost_usd=cost_total,
        )


@dataclass(frozen=True)
class PairOutcome:
    case_id: str
    winner: str
    consistent: bool
    first_shown: str
    cost_usd: float


def load_rubric(suite_path: str | Path) -> str:
    return (Path(suite_path) / "rubric.md").read_text(encoding="utf-8")
