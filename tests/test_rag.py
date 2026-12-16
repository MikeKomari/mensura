"""RAG metrics (ADR 0017): retrieval scorer and faithfulness judge, with no network."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from conftest import write_suite
from fake_provider import FakeProvider
from pydantic import TypeAdapter, ValidationError

from mensura.cache import ResponseCache
from mensura.judge.core import Judge, judge_hash, render_context, rubric_hash
from mensura.scorers.base import ResponseMeta
from mensura.scorers.library import ScorerConfig
from mensura.suite import Case, JudgeSettings, SuiteError, load_suite
from mensura.targets.runtime import TargetCallError

ADAPTER: TypeAdapter[Any] = TypeAdapter(ScorerConfig)
META = ResponseMeta()
RUBRIC = "A claim counts as supported only if the context says it.\nLength is not quality.\n"
CASE = Case(id="q1", input={"question": "When does my card arrive?"}, expected={})
OUTPUT = {
    "answer": "Cards arrive in 3-5 working days.",
    "contexts": [{"id": "kb-1", "text": "Cards are delivered in 3-5 working days."}],
}


def retrieval(output: Any, expected: Any, **options: Any) -> Any:
    config = {"type": "retrieval", "path": "contexts", "expected_path": "must_retrieve"} | options
    return ADAPTER.validate_python(config).score(output, expected, META)


RETRIEVED = {"contexts": [{"id": "a"}, {"id": "x"}, {"id": "b"}, {"id": "a"}]}
WANT = {"must_retrieve": ["a", "b", "c"]}


def test_retrieval_metrics() -> None:
    recall = retrieval(RETRIEVED, WANT)
    assert recall.score == pytest.approx(2 / 3) and not recall.passed
    assert "missed" in recall.detail and "c" in recall.detail
    assert retrieval(RETRIEVED, WANT, metric="precision").score == pytest.approx(2 / 3)
    assert retrieval(RETRIEVED, WANT, metric="mrr").score == 1.0
    assert retrieval(RETRIEVED, WANT, metric="hit").score == 1.0
    assert retrieval(RETRIEVED, WANT, metric="recall", k=2).score == pytest.approx(1 / 3)
    assert retrieval(RETRIEVED, WANT, min_score=0.5).passed


def test_retrieval_accepts_plain_ids_and_scores_bad_output_zero() -> None:
    assert retrieval({"contexts": ["b", "a", "c"]}, WANT).score == 1.0
    assert retrieval({"contexts": ["z", "b"]}, WANT, metric="mrr").score == 0.5
    missing = retrieval({"answer": "x"}, WANT)
    assert (missing.score, missing.passed) == (0.0, False)
    assert retrieval({"contexts": []}, WANT, metric="precision").score == 0.0


def test_retrieval_needs_ids_in_every_case(tmp_path: Path) -> None:
    config = {
        "name": "rag",
        "version": 1,
        "scorers": [{"type": "retrieval", "path": "contexts", "expected_path": "must_retrieve"}],
    }
    cases = [{"id": "q1", "input": "x", "expected": {"must_retrieve": []}}]
    with pytest.raises(SuiteError, match="ids to retrieve"):
        load_suite(write_suite(tmp_path / "s", config, cases))


def faith(provider: FakeProvider, cache: ResponseCache | None = None, **options: Any) -> Judge:
    settings = JudgeSettings.model_validate(
        {
            "model": "openai/gpt-x",
            "kind": "faithfulness",
            "path": "answer",
            "context_path": "contexts",
            "rubric_id": "faithfulness",
        }
        | options
    )
    return Judge(settings, RUBRIC, provider, cache)


def claims(*supported: bool) -> str:
    return json.dumps(
        {
            "claims": [
                {"claim": f"claim {i}", "supported": s, "evidence": ""}
                for i, s in enumerate(supported)
            ]
        }
    )


def test_faithfulness_scores_share_of_supported_claims() -> None:
    provider = FakeProvider(lambda s, u: claims(True, True, False, True))
    result = asyncio.run(faith(provider).score(CASE, OUTPUT))
    assert result.result.score == 0.75 and not result.result.passed
    assert result.raw_score is None
    assert '3 of 4 claims supported; unsupported: "claim 2"' in result.result.detail
    assert asyncio.run(faith(provider, min_supported=0.7).score(CASE, OUTPUT)).result.passed
    system, user = provider.calls[0]
    assert "Only the context counts" in system and "Length is not quality" in system
    assert "[kb-1] Cards are delivered" in user and "ANSWER\nCards arrive" in user


def test_faithfulness_no_claims_is_faithful() -> None:
    result = asyncio.run(faith(FakeProvider(lambda s, u: claims())).score(CASE, OUTPUT))
    assert (result.result.score, result.result.passed) == (1.0, True)
    assert result.result.detail == "no factual claims"


def test_faithfulness_without_context_scores_zero_and_calls_nothing() -> None:
    provider = FakeProvider(lambda s, u: claims(True))
    for output in ({"answer": "x"}, {"answer": "x", "contexts": []}):
        result = asyncio.run(faith(provider).score(CASE, output))
        assert (result.result.score, result.result.detail) == (0.0, "no retrieved context")
    assert provider.calls == []


def test_faithfulness_cuts_long_context_and_says_so() -> None:
    provider = FakeProvider(lambda s, u: claims(True))
    long = {"answer": "a", "contexts": [{"id": "k", "text": "word " * 1000}]}
    result = asyncio.run(faith(provider, max_context_chars=500).score(CASE, long))
    assert "context cut to 500 characters" in result.result.detail
    context = provider.calls[0][1].split("CONTEXT\n", 1)[1].split("\n\nANSWER", 1)[0]
    assert len(context) == 500


def test_faithfulness_malformed_output_retries_once_then_errors() -> None:
    replies = iter(["nope", claims(True)])
    assert asyncio.run(
        faith(FakeProvider(lambda s, u: next(replies))).score(CASE, OUTPUT)
    ).result.passed
    with pytest.raises(TargetCallError, match="malformed"):
        asyncio.run(faith(FakeProvider(lambda s, u: '{"claims": "x"}')).score(CASE, OUTPUT))


def test_faithfulness_cache_and_hash_are_separate_from_rubric_judging(tmp_path: Path) -> None:
    provider = FakeProvider(lambda s, u: claims(True))
    cache = ResponseCache(tmp_path / "c.sqlite")
    first = asyncio.run(faith(provider, cache).score(CASE, OUTPUT))
    second = asyncio.run(faith(provider, cache).score(CASE, OUTPUT))
    assert len(provider.calls) == 1 and first.fresh and not second.fresh
    rubric_settings = JudgeSettings(model="openai/gpt-x")
    faith_settings = faith(provider).settings
    assert judge_hash(rubric_settings, RUBRIC) == rubric_hash(RUBRIC)  # old records stay valid
    assert judge_hash(faith_settings, RUBRIC) != rubric_hash(RUBRIC)


def test_faithfulness_settings_validation() -> None:
    with pytest.raises(ValidationError, match="context_path"):
        JudgeSettings(model="m", kind="faithfulness")
    with pytest.raises(ValidationError, match="only used by a faithfulness judge"):
        JudgeSettings(model="m", context_path="contexts")


def test_render_context_shapes() -> None:
    assert render_context(["one", "two"], "text") == "[1] one\n\n[2] two"
    assert render_context("plain", "text") == "[1] plain"
    assert render_context([{"id": "d", "body": "b"}], "body") == "[d] b"
    assert render_context(None, "text") == ""
