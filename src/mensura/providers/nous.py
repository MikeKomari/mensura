"""Nous Portal provider: an OpenAI-compatible chat-completions gateway (ADR 0014).

The key comes from ``NOUS_API_KEY``. It is sent only in the Authorization header and is
never logged, stored or included in errors.
"""

from __future__ import annotations

import os
from typing import Any

import httpx

from mensura.providers.base import Completion, Message, ProviderError

DEFAULT_BASE_URL = "https://inference-api.nousresearch.com/v1"
KEY_ENV = "NOUS_API_KEY"


class NousProvider:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout_s: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        key = api_key if api_key is not None else os.environ.get(KEY_ENV, "")
        if not key:
            raise ProviderError(f"{KEY_ENV} is not set", retryable=False)
        self._client = httpx.AsyncClient(
            base_url=base_url or os.environ.get("NOUS_BASE_URL", DEFAULT_BASE_URL),
            headers={"Authorization": f"Bearer {key}"},
            timeout=timeout_s,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def complete(
        self,
        messages: list[Message],
        *,
        model: str,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        json_mode: bool = False,
    ) -> Completion:
        body: dict[str, Any] = {
            "model": model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": temperature,
        }
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        try:
            response = await self._client.post("/chat/completions", json=body)
        except httpx.TimeoutException as exc:
            raise ProviderError(f"timeout calling {model}", retryable=True) from exc
        except httpx.TransportError as exc:
            raise ProviderError(
                f"network error calling {model}: {type(exc).__name__}", retryable=True
            ) from exc
        if response.status_code == 429 or response.status_code >= 500:
            retry_after = response.headers.get("retry-after")
            raise ProviderError(
                f"{model}: HTTP {response.status_code}",
                retryable=True,
                retry_after_s=float(retry_after) if retry_after and retry_after.isdigit() else None,
            )
        if response.status_code >= 400:
            raise ProviderError(
                f"{model}: HTTP {response.status_code}: {response.text[:200]}", retryable=False
            )
        try:
            data = response.json()
            choice = data["choices"][0]
            text = choice["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"{model}: unexpected response shape", retryable=True) from exc
        usage = data.get("usage") or {}
        cost = usage.get("cost")
        return Completion(
            text=text,
            model=str(data.get("model") or model),
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
            cost_usd=float(cost) if isinstance(cost, int | float) else None,
        )
