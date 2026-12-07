"""The provider interface: one chat completion in, text plus usage out."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class ProviderError(RuntimeError):
    """A provider call failed. ``retryable`` is true for rate limits, 5xx and timeouts."""

    def __init__(self, message: str, *, retryable: bool, retry_after_s: float | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.retry_after_s = retry_after_s


@dataclass(frozen=True)
class Message:
    role: str
    content: str


@dataclass(frozen=True)
class Completion:
    text: str
    model: str
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None


class LLMProvider(Protocol):
    async def complete(
        self,
        messages: list[Message],
        *,
        model: str,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        json_mode: bool = False,
    ) -> Completion: ...


def model_family(model: str) -> str:
    """Family of a gateway model id: ``google/gemini-3.5-flash-lite`` -> ``google``."""
    return model.split("/", 1)[0].lstrip("~") if "/" in model else model
