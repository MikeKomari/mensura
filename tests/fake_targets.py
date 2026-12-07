"""Deterministic fake targets for tests. Inputs look like {"text": "t<i>"}; odd i -> "yes"."""

from __future__ import annotations

from typing import Any

from mensura.providers.base import ProviderError

CALLS: dict[str, int] = {}


def _label(request: dict[str, Any]) -> str:
    index = int(request["input"]["text"].lstrip("t").split()[0])
    label = "yes" if index % 2 else "no"
    if request["case_id"] in request["params"].get("flip", []):
        label = "no" if label == "yes" else "yes"
    return label


def classify(request: dict[str, Any]) -> dict[str, Any]:
    return {
        "output": {"label": _label(request)},
        "usage": {
            "input_tokens": 10,
            "output_tokens": 2,
            "cost_usd": request["params"].get("cost", 0.001),
            "model": "fake/model-1",
        },
    }


async def classify_async(request: dict[str, Any]) -> dict[str, Any]:
    return classify(request)


def flaky(request: dict[str, Any]) -> dict[str, Any]:
    key = f"{request['case_id']}-{request['repeat']}"
    CALLS[key] = CALLS.get(key, 0) + 1
    if CALLS[key] <= request["params"].get("fail_times", 1):
        raise ProviderError("HTTP 503", retryable=True)
    return classify(request)


def broken(request: dict[str, Any]) -> dict[str, Any]:
    raise ValueError("boom")


def raw_text(request: dict[str, Any]) -> str:
    return "not the contract"


COUNTER = {"n": 0}


def drifting(request: dict[str, Any]) -> dict[str, Any]:
    """Different output on every call, like an LLM at temperature > 0."""
    COUNTER["n"] += 1
    return {"output": {"label": f"v{COUNTER['n']}"}}
