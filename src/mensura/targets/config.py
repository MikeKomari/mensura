"""Target configuration: how to call the system under test (TSD "Target contract").

All three kinds share one contract. Mensura sends
``{"input": ..., "params": {...}, "case_id": "...", "repeat": 0}`` and expects
``{"output": ..., "usage": {"input_tokens", "output_tokens", "cost_usd", "model"}}``
(``usage`` optional). HTTP targets map their own request and response shapes onto it.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

_ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]*$")


class TargetError(ValueError):
    """The target file is invalid."""


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    version: str = Field(min_length=1)
    fingerprint_files: list[str] = Field(default_factory=list)
    timeout_s: float = Field(default=60.0, gt=0)
    retries: int = Field(default=3, ge=0, le=10)
    concurrency: int = Field(default=4, ge=1, le=64)
    params: dict[str, Any] = Field(default_factory=dict)


class HttpResponseMap(BaseModel):
    """Dotted paths (``$.a.b``) into the endpoint's JSON response."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    output: str = "$"
    input_tokens: str | None = None
    output_tokens: str | None = None
    cost_usd: str | None = None
    model: str | None = None


class HttpSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    method: Literal["GET", "POST", "PUT", "PATCH"] = "POST"
    url: str
    headers: dict[str, str] = Field(default_factory=dict)
    headers_from_env: dict[str, str] = Field(
        default_factory=dict,
        description="Header name -> environment variable name. Secrets never live in the YAML.",
    )
    body: Any = Field(
        default="$",
        description="Request body template. Strings starting with '$.' are replaced by values "
        "from the request envelope, e.g. '$.input.text'. '$' sends the whole envelope.",
    )
    response: HttpResponseMap = Field(default_factory=HttpResponseMap)

    @field_validator("url")
    @classmethod
    def _http_url(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("url must start with http:// or https://")
        return value

    @field_validator("headers")
    @classmethod
    def _no_inline_secrets(cls, value: dict[str, str]) -> dict[str, str]:
        for header in value:
            if header.lower() in {
                "authorization",
                "x-api-key",
                "api-key",
                "x-goog-api-key",
                "cookie",
            }:
                raise ValueError(f"put {header!r} in headers_from_env, not inline")
        return value

    @field_validator("headers_from_env")
    @classmethod
    def _env_names(cls, value: dict[str, str]) -> dict[str, str]:
        for env in value.values():
            if not _ENV_NAME.match(env):
                raise ValueError(f"{env!r} is not an environment variable name")
        return value


class HttpTarget(_Base):
    kind: Literal["http"] = "http"
    http: HttpSpec


class PythonSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    callable: str = Field(description="'package.module:function'")

    @field_validator("callable")
    @classmethod
    def _shape(cls, value: str) -> str:
        if not re.match(r"^[A-Za-z_][\w.]*:[A-Za-z_]\w*$", value):
            raise ValueError("callable must look like 'package.module:function'")
        return value


class PythonTarget(_Base):
    kind: Literal["python"] = "python"
    python: PythonSpec


class ShellSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    argv: list[str] = Field(min_length=1, description="Run without a shell; request JSON on stdin.")
    env_passthrough: list[str] = Field(default_factory=list)


class ShellTarget(_Base):
    kind: Literal["shell"] = "shell"
    shell: ShellSpec


TargetConfig = Annotated[HttpTarget | PythonTarget | ShellTarget, Field(discriminator="kind")]


class _Wrapper(BaseModel):
    target: TargetConfig


def load_target(path: str | Path, root: str | Path | None = None) -> tuple[TargetConfig, str]:
    """Load a target file and return it with its fingerprint.

    The fingerprint is SHA-256 over the target file and every ``fingerprint_files`` entry
    (relative to ``root``, default: current directory). It is part of the cache key (ADR 0004).
    """
    file = Path(path)
    base = Path(root) if root is not None else Path.cwd()
    if not file.is_file():
        raise TargetError(f"{file}: not found")
    try:
        raw = yaml.safe_load(file.read_text(encoding="utf-8"))
        target = _Wrapper.model_validate({"target": raw}).target
    except yaml.YAMLError as exc:
        raise TargetError(f"{file}: invalid YAML: {exc}") from exc
    except ValidationError as exc:
        msgs = "; ".join(
            f"{'.'.join(str(x) for x in e['loc'][1:])}: {e['msg']}" for e in exc.errors()
        )
        raise TargetError(f"{file}: {msgs}") from exc
    digest = hashlib.sha256()
    digest.update(json.dumps(target.model_dump(mode="json"), sort_keys=True).encode())
    for rel in target.fingerprint_files:
        extra = base / rel
        if not extra.is_file():
            raise TargetError(f"{file}: fingerprint file {rel!r} not found under {base}")
        digest.update(rel.encode())
        digest.update(b"\0")
        digest.update(extra.read_bytes())
    return target, digest.hexdigest()
