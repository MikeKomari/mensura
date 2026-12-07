"""Call a target once. Every kind returns a ``TargetResponse`` or raises ``TargetCallError``.

Errors (no usable response) are raised; odd but readable responses are returned as-is so the
scorers can judge them (ADR 0011).
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import json
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from mensura.providers.base import ProviderError
from mensura.scorers.base import MISSING, get_path
from mensura.targets.config import HttpTarget, PythonTarget, ShellTarget, TargetConfig


class TargetCallError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool, retry_after_s: float | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.retry_after_s = retry_after_s


@dataclass(frozen=True)
class Usage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    model: str | None = None


@dataclass(frozen=True)
class TargetResponse:
    output: Any
    usage: Usage = field(default_factory=Usage)
    latency_ms: float = 0.0


def envelope(case_input: Any, params: dict[str, Any], case_id: str, repeat: int) -> dict[str, Any]:
    return {"input": case_input, "params": params, "case_id": case_id, "repeat": repeat}


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def _int(value: Any) -> int | None:
    number = _num(value)
    return int(number) if number is not None else None


def parse_contract(data: Any) -> tuple[Any, Usage]:
    """Read ``{"output": ..., "usage": {...}}``. Anything else is treated as the output itself."""
    if isinstance(data, dict) and "output" in data:
        raw_usage = data.get("usage") or {}
        usage = Usage(
            input_tokens=_int(raw_usage.get("input_tokens")),
            output_tokens=_int(raw_usage.get("output_tokens")),
            cost_usd=_num(raw_usage.get("cost_usd")),
            model=str(raw_usage["model"]) if raw_usage.get("model") else None,
        )
        return data["output"], usage
    return data, Usage()


Caller = Callable[[dict[str, Any]], Awaitable[tuple[Any, Usage]]]


class TargetRuntime:
    """Holds clients and loaded callables for one target; use ``async with``."""

    def __init__(self, target: TargetConfig, transport: httpx.AsyncBaseTransport | None = None):
        self.target = target
        self._transport = transport
        self._http: httpx.AsyncClient | None = None
        self._callable: Callable[..., Any] | None = None

    async def __aenter__(self) -> TargetRuntime:
        if isinstance(self.target, HttpTarget):
            self._http = httpx.AsyncClient(timeout=self.target.timeout_s, transport=self._transport)
        elif isinstance(self.target, PythonTarget):
            self._callable = _load_callable(self.target.python.callable)
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._http is not None:
            await self._http.aclose()

    async def call(self, request: dict[str, Any]) -> TargetResponse:
        started = time.perf_counter()
        try:
            output, usage = await asyncio.wait_for(self._dispatch(request), self.target.timeout_s)
        except TimeoutError as exc:
            raise TargetCallError(
                f"timed out after {self.target.timeout_s:.0f}s", retryable=True
            ) from exc
        return TargetResponse(
            output=output, usage=usage, latency_ms=(time.perf_counter() - started) * 1000
        )

    async def _dispatch(self, request: dict[str, Any]) -> tuple[Any, Usage]:
        target = self.target
        if isinstance(target, PythonTarget):
            return await self._call_python(request)
        if isinstance(target, HttpTarget):
            return await self._call_http(target, request)
        return await _call_shell(target, request)

    async def _call_python(self, request: dict[str, Any]) -> tuple[Any, Usage]:
        assert self._callable is not None
        try:
            if inspect.iscoroutinefunction(self._callable):
                result = await self._callable(request)
            else:
                result = await asyncio.to_thread(self._callable, request)
        except ProviderError as exc:
            raise TargetCallError(
                str(exc), retryable=exc.retryable, retry_after_s=exc.retry_after_s
            ) from exc
        except TargetCallError:
            raise
        except Exception as exc:
            raise TargetCallError(
                f"callable raised {type(exc).__name__}: {exc}", retryable=False
            ) from exc
        return parse_contract(result)

    async def _call_http(self, target: HttpTarget, request: dict[str, Any]) -> tuple[Any, Usage]:
        assert self._http is not None
        spec = target.http
        headers = dict(spec.headers)
        for header, env in spec.headers_from_env.items():
            value = os.environ.get(env)
            if not value:
                raise TargetCallError(f"environment variable {env} is not set", retryable=False)
            headers[header] = value
        body = render_template(spec.body, request)
        try:
            if spec.method == "GET":
                response = await self._http.get(
                    spec.url, params=body if isinstance(body, dict) else None, headers=headers
                )
            else:
                response = await self._http.request(
                    spec.method, spec.url, json=body, headers=headers
                )
        except httpx.TimeoutException as exc:
            raise TargetCallError("HTTP timeout", retryable=True) from exc
        except httpx.TransportError as exc:
            raise TargetCallError(
                f"HTTP connection error: {type(exc).__name__}", retryable=True
            ) from exc
        if response.status_code == 429 or response.status_code >= 500:
            retry_after = response.headers.get("retry-after")
            raise TargetCallError(
                f"HTTP {response.status_code}",
                retryable=True,
                retry_after_s=float(retry_after) if retry_after and retry_after.isdigit() else None,
            )
        if response.status_code >= 400:
            raise TargetCallError(f"HTTP {response.status_code}", retryable=False)
        try:
            data = response.json()
        except ValueError:
            return response.text, Usage()
        mapping = spec.response
        output = get_path(data, mapping.output)

        def pick(path: str | None) -> Any:
            value = get_path(data, path) if path else None
            return None if value is MISSING else value

        usage = Usage(
            input_tokens=_int(pick(mapping.input_tokens)),
            output_tokens=_int(pick(mapping.output_tokens)),
            cost_usd=_num(pick(mapping.cost_usd)),
            model=str(pick(mapping.model)) if pick(mapping.model) else None,
        )
        return (None if output is MISSING else output), usage


def render_template(template: Any, request: dict[str, Any]) -> Any:
    """Replace ``$`` / ``$.path`` strings in a JSON template with values from the request."""
    if isinstance(template, str) and (template == "$" or template.startswith("$.")):
        value = get_path(request, template)
        return None if value is MISSING else value
    if isinstance(template, dict):
        return {k: render_template(v, request) for k, v in template.items()}
    if isinstance(template, list):
        return [render_template(v, request) for v in template]
    return template


def _load_callable(spec: str) -> Callable[..., Any]:
    module_name, func_name = spec.split(":", 1)
    try:
        module = importlib.import_module(module_name)
    except ImportError as exc:
        raise TargetCallError(f"cannot import {module_name!r}: {exc}", retryable=False) from exc
    func: object = getattr(module, func_name, None)
    if not callable(func):
        raise TargetCallError(f"{spec!r} is not a callable", retryable=False)
    return func


async def _call_shell(target: ShellTarget, request: dict[str, Any]) -> tuple[Any, Usage]:
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "PYTHONPATH") if k in os.environ}
    env.update({k: os.environ[k] for k in target.shell.env_passthrough if k in os.environ})
    try:
        process = await asyncio.create_subprocess_exec(
            *target.shell.argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
    except OSError as exc:
        raise TargetCallError(
            f"cannot start {target.shell.argv[0]!r}: {exc}", retryable=False
        ) from exc
    try:
        stdout, stderr = await process.communicate(json.dumps(request).encode())
    except asyncio.CancelledError:
        process.kill()
        await process.wait()
        raise
    if process.returncode != 0:
        tail = stderr.decode(errors="replace").strip()[-200:]
        raise TargetCallError(f"exit code {process.returncode}: {tail}", retryable=True)
    text = stdout.decode(errors="replace")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return text, Usage()
    return parse_contract(data)
