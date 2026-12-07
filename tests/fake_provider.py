"""A scripted LLM provider for judge tests: no network, deterministic."""

from __future__ import annotations

import json
from collections.abc import Callable

from mensura.providers.base import Completion, Message


def score_by_keyword(system: str, user: str) -> str:
    """Pointwise: 5 if the scored response contains 'good', else 1. Pairwise: prefer 'good'."""
    if "RESPONSE A" in user:
        a = user.split("RESPONSE A", 1)[1].split("RESPONSE B", 1)[0]
        b = user.split("RESPONSE B", 1)[1]
        winner = (
            "A"
            if "good" in a and "good" not in b
            else "B"
            if "good" in b and "good" not in a
            else "tie"
        )
        return json.dumps({"winner": winner, "reason": "by keyword"})
    subject = user.split("RESPONSE TO SCORE", 1)[1]
    return json.dumps({"score": 5 if "good" in subject else 1, "reason": "by keyword"})


class FakeProvider:
    def __init__(self, reply: Callable[[str, str], str] = score_by_keyword, cost: float = 0.0001):
        self.reply = reply
        self.cost = cost
        self.calls: list[tuple[str, str]] = []

    async def complete(
        self,
        messages: list[Message],
        *,
        model: str,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        json_mode: bool = False,
    ) -> Completion:
        assert temperature == 0.0
        system, user = messages[0].content, messages[1].content
        self.calls.append((system, user))
        return Completion(self.reply(system, user), model, 10, 5, self.cost)
