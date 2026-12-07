"""Run records on disk (ADR 0006): ``manifest.json`` + ``results.jsonl`` per run."""

from __future__ import annotations

import json
import os
import secrets
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from mensura.scorers.base import ScoreResult

MANIFEST_SCHEMA_VERSION = 1
RunStatus = Literal["running", "completed", "aborted", "error"]


class RepeatRecord(BaseModel):
    """One call of the target on one case (one line of results.jsonl)."""

    model_config = ConfigDict(frozen=True)

    case_id: str
    repeat: int
    output: Any = None
    error: str | None = None
    latency_ms: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    model: str | None = None
    cache_hit: bool = False
    attempts: int = 1
    scores: dict[str, ScoreResult] = Field(default_factory=dict)


class Totals(BaseModel):
    calls: int = 0
    fresh_calls: int = 0
    cache_hits: int = 0
    errors: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    spent_usd: float = 0.0
    """Money spent by this run: fresh calls only, target and judge."""
    cost_reported_calls: int = 0
    run_cost_usd: float = 0.0
    """What all repeats cost when first made (cache hits included); used to compare versions."""
    judge_spent_usd: float = 0.0


class Manifest(BaseModel):
    schema_version: int = MANIFEST_SCHEMA_VERSION
    run_id: str
    status: RunStatus
    mensura_version: str
    git_sha: str | None = None
    suite_name: str
    suite_path: str
    suite_hash: str
    target_name: str
    target_version: str
    target_kind: str
    target_fingerprint: str
    target_params: dict[str, Any] = Field(default_factory=dict)
    repeats: int
    use_cache: bool
    budget_usd: float | None = None
    started_at: str
    finished_at: str | None = None
    abort_reason: str | None = None
    models: list[str] = Field(default_factory=list)
    judge_model: str | None = None
    rubric_hash: str | None = None
    totals: Totals = Field(default_factory=Totals)


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def time_id() -> str:
    """Sortable UTC timestamp with milliseconds, plus a random suffix to avoid collisions."""
    now = datetime.now(UTC)
    return now.strftime("%Y%m%dT%H%M%S") + f"{now.microsecond // 1000:03d}Z-" + secrets.token_hex(3)


def new_run_id() -> str:
    return time_id()


def write_json_atomic(path: Path, data: Any) -> None:
    """Write to a temp file in the same folder, then rename, so readers never see half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=path.suffix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class RunStore:
    """Folder layout under the state directory (default ``.mensura``)."""

    def __init__(self, root: str | Path):
        self.root = Path(root)

    def run_dir(self, run_id: str) -> Path:
        return self.root / "runs" / run_id

    def write_manifest(self, manifest: Manifest) -> None:
        write_json_atomic(
            self.run_dir(manifest.run_id) / "manifest.json", manifest.model_dump(mode="json")
        )

    def read_manifest(self, run_id: str) -> Manifest:
        path = self.run_dir(run_id) / "manifest.json"
        if not path.is_file():
            raise FileNotFoundError(f"run {run_id!r} not found under {self.root / 'runs'}")
        return Manifest.model_validate_json(path.read_text(encoding="utf-8"))

    def read_results(self, run_id: str) -> list[RepeatRecord]:
        path = self.run_dir(run_id) / "results.jsonl"
        if not path.is_file():
            return []
        return [
            RepeatRecord.model_validate_json(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def list_run_ids(self) -> list[str]:
        runs = self.root / "runs"
        return (
            sorted(
                (p.name for p in runs.iterdir() if (p / "manifest.json").is_file()), reverse=True
            )
            if runs.is_dir()
            else []
        )
