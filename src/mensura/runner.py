"""Run a target on a suite: repeats, concurrency, timeouts, retries, cache, budget cap."""

from __future__ import annotations

import asyncio
import random
import subprocess
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from mensura import __version__
from mensura.cache import ResponseCache, cache_key
from mensura.runs import Manifest, RepeatRecord, RunStore, Totals, new_run_id, now_iso
from mensura.scorers.base import ResponseMeta, ScoreResult
from mensura.scoring import JUDGE, evaluate
from mensura.suite import Case, Suite
from mensura.targets.config import TargetConfig
from mensura.targets.runtime import TargetCallError, TargetResponse, TargetRuntime, envelope


@dataclass(frozen=True)
class JudgeOutcome:
    result: ScoreResult
    cost_usd: float | None
    fresh: bool


JudgeFn = Callable[[Case, object], Awaitable[JudgeOutcome]]


@dataclass(frozen=True)
class RunOptions:
    state_dir: Path = Path(".mensura")
    repeats: int | None = None
    use_cache: bool = True
    budget_usd: float | None = None
    concurrency: int | None = None
    backoff_base_s: float = 0.5
    max_backoff_s: float = 20.0


class BudgetExceeded(RuntimeError):
    pass


def git_sha() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


class _Ledger:
    """Tracks spend against the budget. Shared by all concurrent calls of one run."""

    def __init__(self, budget: float | None):
        self.budget = budget
        self.totals = Totals()
        self.models: set[str] = set()
        self.aborted: str | None = None
        self.lock = asyncio.Lock()

    def check(self) -> None:
        if self.aborted:
            raise BudgetExceeded(self.aborted)
        if self.budget is not None and self.totals.spent_usd >= self.budget:
            self.aborted = (
                f"budget cap reached: spent ${self.totals.spent_usd:.4f} of ${self.budget:.4f}"
            )
            raise BudgetExceeded(self.aborted)

    def add(self, record: RepeatRecord, fresh_cost: float, judge_cost: float) -> None:
        t = self.totals
        t.calls += 1
        if record.error is not None:
            t.errors += 1
            return
        t.cache_hits += int(record.cache_hit)
        t.fresh_calls += int(not record.cache_hit)
        t.input_tokens += record.input_tokens or 0
        t.output_tokens += record.output_tokens or 0
        if record.cost_usd is not None:
            t.cost_reported_calls += 1
            t.run_cost_usd += record.cost_usd
        t.spent_usd += fresh_cost + judge_cost
        t.judge_spent_usd += judge_cost
        if record.model:
            self.models.add(record.model)


async def execute_run(
    suite: Suite,
    target: TargetConfig,
    fingerprint: str,
    options: RunOptions,
    *,
    judge: JudgeFn | None = None,
    judge_model: str | None = None,
    rubric_hash: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Manifest:
    """Run every case ``repeats`` times and return the final manifest. Call errors never raise."""
    store = RunStore(options.state_dir)
    repeats = options.repeats or suite.config.repeats
    manifest = Manifest(
        run_id=new_run_id(),
        status="running",
        mensura_version=__version__,
        git_sha=git_sha(),
        suite_name=suite.name,
        suite_path=suite.path,
        suite_hash=suite.suite_hash,
        target_name=target.name,
        target_version=target.version,
        target_kind=target.kind,
        target_fingerprint=fingerprint,
        target_params=target.params,
        repeats=repeats,
        use_cache=options.use_cache,
        budget_usd=options.budget_usd,
        started_at=now_iso(),
        judge_model=judge_model,
        rubric_hash=rubric_hash,
    )
    store.write_manifest(manifest)
    results_path = store.run_dir(manifest.run_id) / "results.jsonl"
    ledger = _Ledger(options.budget_usd)
    cache = ResponseCache(options.state_dir / "cache.sqlite")
    semaphore = asyncio.Semaphore(options.concurrency or target.concurrency)
    write_lock = asyncio.Lock()
    status: str = "completed"
    try:
        with results_path.open("a", encoding="utf-8") as sink:
            async with TargetRuntime(target, transport=transport) as runtime:

                async def one(case: Case, repeat: int) -> None:
                    async with semaphore:
                        record, fresh_cost, judge_cost = await _run_one(
                            case,
                            repeat,
                            suite,
                            target,
                            fingerprint,
                            runtime,
                            cache,
                            options,
                            ledger,
                            judge,
                        )
                    async with write_lock:
                        ledger.add(record, fresh_cost, judge_cost)
                        sink.write(record.model_dump_json() + "\n")
                        sink.flush()

                await asyncio.gather(*(one(c, r) for c in suite.cases for r in range(repeats)))
        if ledger.aborted:
            status = "aborted"
    except Exception as exc:  # unexpected: record it, never report completed
        status = "error"
        manifest = manifest.model_copy(update={"abort_reason": f"{type(exc).__name__}: {exc}"})
        raise
    finally:
        cache.close()
        manifest = manifest.model_copy(
            update={
                "status": status,
                "finished_at": now_iso(),
                "totals": ledger.totals,
                "models": sorted(ledger.models),
                "abort_reason": ledger.aborted or manifest.abort_reason,
            }
        )
        store.write_manifest(manifest)
    return manifest


async def _run_one(
    case: Case,
    repeat: int,
    suite: Suite,
    target: TargetConfig,
    fingerprint: str,
    runtime: TargetRuntime,
    cache: ResponseCache,
    options: RunOptions,
    ledger: _Ledger,
    judge: JudgeFn | None,
) -> tuple[RepeatRecord, float, float]:
    request = envelope(case.input, target.params, case.id, repeat)
    key = cache_key(
        namespace="target",
        name=target.name,
        version=target.version,
        fingerprint=fingerprint,
        payload={"input": case.input, "params": target.params},
        repeat=repeat,
    )
    response = cache.get(key) if options.use_cache else None
    cache_hit = response is not None
    attempts = 0
    fresh_cost = 0.0
    if response is None:
        try:
            response, attempts = await _call_with_retries(
                runtime, request, target.retries, options, ledger
            )
        except BudgetExceeded as exc:
            return (
                RepeatRecord(case_id=case.id, repeat=repeat, error=f"not run: {exc}", attempts=0),
                0.0,
                0.0,
            )
        except TargetCallError as exc:
            return (
                RepeatRecord(
                    case_id=case.id,
                    repeat=repeat,
                    error=str(exc),
                    attempts=attempts or target.retries + 1,
                ),
                0.0,
                0.0,
            )
        fresh_cost = response.usage.cost_usd or 0.0
        cache.put(key, target.name, response)

    meta = ResponseMeta(latency_ms=response.latency_ms, cost_usd=response.usage.cost_usd)
    scores = evaluate(suite.config, case, response.output, meta)
    judge_cost = 0.0
    if judge is not None:
        try:
            outcome, _ = await _retrying(
                lambda: judge(case, response.output), target.retries, options, ledger
            )
        except BudgetExceeded as exc:
            return (
                _error_record(case, repeat, response, cache_hit, f"judge not run: {exc}"),
                fresh_cost,
                0.0,
            )
        except TargetCallError as exc:
            return (
                _error_record(case, repeat, response, cache_hit, f"judge: {exc}"),
                fresh_cost,
                0.0,
            )
        scores[JUDGE] = outcome.result
        judge_cost = (outcome.cost_usd or 0.0) if outcome.fresh else 0.0
    record = RepeatRecord(
        case_id=case.id,
        repeat=repeat,
        output=response.output,
        latency_ms=response.latency_ms,
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
        cost_usd=response.usage.cost_usd,
        model=response.usage.model,
        cache_hit=cache_hit,
        attempts=attempts,
        scores=scores,
    )
    return record, fresh_cost, judge_cost


def _error_record(
    case: Case, repeat: int, response: TargetResponse, cache_hit: bool, error: str
) -> RepeatRecord:
    return RepeatRecord(
        case_id=case.id,
        repeat=repeat,
        output=response.output,
        error=error,
        latency_ms=response.latency_ms,
        cost_usd=response.usage.cost_usd,
        model=response.usage.model,
        cache_hit=cache_hit,
    )


async def _call_with_retries(
    runtime: TargetRuntime,
    request: dict[str, object],
    retries: int,
    options: RunOptions,
    ledger: _Ledger,
) -> tuple[TargetResponse, int]:
    return await _retrying(lambda: runtime.call(request), retries, options, ledger)


async def _retrying[T](
    call: Callable[[], Awaitable[T]], retries: int, options: RunOptions, ledger: _Ledger
) -> tuple[T, int]:
    """Retry retryable errors (429, 5xx, timeouts) with exponential backoff and jitter.

    The budget is checked before every attempt, so retries can never overspend.
    """
    attempt = 0
    while True:
        async with ledger.lock:
            ledger.check()
        attempt += 1
        try:
            return await call(), attempt
        except TargetCallError as exc:
            if not exc.retryable or attempt > retries:
                raise
            delay = exc.retry_after_s or min(
                options.max_backoff_s, options.backoff_base_s * 2 ** (attempt - 1)
            )
            await asyncio.sleep(delay + random.uniform(0, options.backoff_base_s / 2))
