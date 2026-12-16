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
FAITHFULNESS_PROMPT_VERSION = "faithfulness-v1"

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


_FAITHFULNESS_SYSTEM = """You check whether an ANSWER is supported by the CONTEXT that was retrieved for it.

Steps:
1. List every factual claim the answer makes. Ignore greetings, hedges and questions. If the answer makes no factual claim (for example, it says it does not know), return an empty list.
2. For each claim, decide whether the CONTEXT states it or directly implies it. Only the context counts: general knowledge, plausibility and the request do not.
3. Longer is not better: judge each claim, not the length or tone of the answer.
4. Answer with JSON only: {{"claims": [{{"claim": "<the claim>", "supported": true | false, "evidence": "<short quote from the context, or empty>"}}]}}

GUIDANCE FROM THE SUITE OWNER
{rubric}"""


class Claim(BaseModel):
    claim: str = Field(min_length=1, max_length=1000)
    supported: bool
    evidence: str = Field(default="", max_length=2000)


class FaithVerdict(BaseModel):
    claims: list[Claim] = Field(max_length=50)


class PointVerdict(BaseModel):
    score: int = Field(ge=1, le=5)
    reason: str = Field(min_length=1, max_length=2000)


class PairVerdict(BaseModel):
    winner: Literal["A", "B", "tie"]
    reason: str = Field(min_length=1, max_length=2000)


def rubric_hash(rubric: str) -> str:
    return hashlib.sha256((JUDGE_PROMPT_VERSION + "\0" + rubric).encode()).hexdigest()


def judge_hash(settings: JudgeSettings, rubric: str) -> str:
    """Identity of the judge's instructions; cache entries and calibrations are tied to it.

    Rubric judging keeps ``rubric_hash`` unchanged so existing calibration records stay valid.
    """
    if settings.kind == "faithfulness":
        return hashlib.sha256((FAITHFULNESS_PROMPT_VERSION + "\0" + rubric).encode()).hexdigest()
    return rubric_hash(rubric)


def render_context(value: Any, text_key: str) -> str:
    """Retrieved context as numbered plain text; ``""`` when there is none."""
    if value is MISSING or value is None:
        return ""
    items = value if isinstance(value, list) else [value]
    parts: list[str] = []
    for i, item in enumerate(items, start=1):
        if isinstance(item, dict):
            text = item.get(text_key)
            label = item.get("id", i)
            body = text if isinstance(text, str) else _render(item)
        else:
            label, body = i, _render(item)
        if body.strip():
            parts.append(f"[{label}] {body.strip()}")
    return "\n\n".join(parts)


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
    raw_score: int | None  # 1-5 for rubric judging; None for faithfulness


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
        self.rubric_hash = judge_hash(settings, rubric)
        self.provider = provider
        self.cache = cache

    def _subject(self, output: Any) -> Any:
        value = get_path(output, self.settings.path)
        return "(missing)" if value is MISSING else value

    async def _ask(
        self,
        system: str,
        user: str,
        key_payload: dict[str, Any],
        use_cache: bool,
        max_tokens: int = 300,
    ) -> tuple[str, float | None, bool]:
        fingerprint = (
            FAITHFULNESS_PROMPT_VERSION
            if self.settings.kind == "faithfulness"
            else JUDGE_PROMPT_VERSION
        )
        key = cache_key(
            namespace="judge",
            name=self.settings.model,
            version=self.rubric_hash,
            fingerprint=fingerprint,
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
                max_tokens=max_tokens,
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
        if self.settings.kind == "faithfulness":
            return await self._score_faithfulness(case, output, use_cache)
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

    async def _score_faithfulness(self, case: Case, output: Any, use_cache: bool) -> JudgeResult:
        """Share of the answer's claims supported by the retrieved context (ADR 0017)."""
        settings = self.settings
        context = render_context(get_path(output, settings.context_path), settings.context_text_key)
        if not context:
            return JudgeResult(
                ScoreResult(score=0.0, passed=False, detail="no retrieved context"),
                None,
                False,
                None,
            )
        cut = len(context) > settings.max_context_chars
        if cut:
            context = context[: settings.max_context_chars]
        answer = self._subject(output)
        user = f"REQUEST\n{_render(case.input)}\n\nCONTEXT\n{context}\n\nANSWER\n{_render(answer)}"
        system = _FAITHFULNESS_SYSTEM.format(rubric=self.rubric)
        cost_total, fresh_any = 0.0, False
        for attempt in range(2):  # one retry on malformed output, then it is an error
            payload = {
                "mode": "faithfulness",
                "input": case.input,
                "context": context,
                "response": answer,
                "attempt": attempt,
            }
            text, cost, fresh = await self._ask(system, user, payload, use_cache, max_tokens=1200)
            cost_total += cost or 0.0
            fresh_any = fresh_any or fresh
            try:
                verdict = FaithVerdict.model_validate_json(text)
            except ValidationError:
                continue
            total = len(verdict.claims)
            supported = sum(1 for c in verdict.claims if c.supported)
            value = supported / total if total else 1.0
            passed = value >= settings.min_supported - 1e-9
            if total == 0:
                detail = "no factual claims"
            else:
                detail = f"{supported} of {total} claims supported"
                unsupported = [c.claim for c in verdict.claims if not c.supported]
                if unsupported:
                    shown = "; ".join(f'"{x[:80]}"' for x in unsupported[:3])
                    detail += f"; unsupported: {shown}"
            if cut:
                detail += f" (context cut to {settings.max_context_chars} characters)"
            return JudgeResult(
                ScoreResult(score=value, passed=passed, detail=detail),
                cost_total,
                fresh_any,
                None,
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
