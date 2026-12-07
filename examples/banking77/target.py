"""Demo target: route a bank customer's message to an intent and draft a first reply.

A Python-callable target (see docs/TSD.md "Target contract"). Params:
  model        Nous Portal model id, e.g. deepseek/deepseek-v4.1-flash
  prompt_file  path to the system prompt, relative to the working directory
  temperature  sampling temperature (default 0)
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from mensura.providers.base import Message
from mensura.providers.nous import NousProvider

_providers: dict[int, NousProvider] = {}


def _provider() -> NousProvider:
    # httpx clients are bound to one event loop; keep one client per loop.
    loop_id = id(asyncio.get_running_loop())
    if loop_id not in _providers:
        _providers[loop_id] = NousProvider()
    return _providers[loop_id]


async def classify(request: dict[str, Any]) -> dict[str, Any]:
    params = request["params"]
    system = Path(params["prompt_file"]).read_text(encoding="utf-8")
    completion = await _provider().complete(
        [Message("system", system), Message("user", request["input"]["message"])],
        model=params["model"],
        temperature=float(params.get("temperature", 0.0)),
        max_tokens=int(params.get("max_tokens", 400)),
        json_mode=True,
    )
    try:
        output: Any = json.loads(completion.text)
    except json.JSONDecodeError:
        output = completion.text  # off-format output is the model's behaviour: scored, not an error
    return {
        "output": output,
        "usage": {
            "input_tokens": completion.input_tokens,
            "output_tokens": completion.output_tokens,
            "cost_usd": completion.cost_usd,
            "model": completion.model,
        },
    }
