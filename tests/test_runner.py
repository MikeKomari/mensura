import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import fake_targets
import httpx
import pytest
from conftest import BASIC_CONFIG, basic_cases, write_suite

from mensura.runner import RunOptions, execute_run
from mensura.runs import RunStore
from mensura.suite import load_suite
from mensura.targets.config import HttpTarget, PythonTarget, ShellTarget


def python_target(callable_: str = "fake_targets:classify", **params: Any) -> PythonTarget:
    return PythonTarget.model_validate(
        {
            "name": "fake",
            "version": "1",
            "kind": "python",
            "python": {"callable": callable_},
            "params": params,
            "retries": 2,
        }
    )


def run(suite_dir: Path, target: Any, state: Path, **opts: Any) -> Any:
    options = RunOptions(state_dir=state, backoff_base_s=0.001, **opts)
    return asyncio.run(execute_run(load_suite(suite_dir), target, "fp", options))


def comparable(record: Any) -> dict[str, Any]:
    return record.model_dump(exclude={"cache_hit", "attempts"})


def test_completed_run_writes_manifest_and_results(basic_suite: Path, tmp_path: Path) -> None:
    manifest = run(basic_suite, python_target(), tmp_path / "state")
    assert manifest.status == "completed"
    records = RunStore(tmp_path / "state").read_results(manifest.run_id)
    assert len(records) == 4 * 3
    assert all(r.scores["json_fields"].passed for r in records)
    assert manifest.totals.calls == 12 and manifest.totals.errors == 0
    assert manifest.totals.spent_usd == pytest.approx(12 * 0.001)
    assert manifest.models == ["fake/model-1"]


def test_cache_hits_are_identical_to_original(basic_suite: Path, tmp_path: Path) -> None:
    state = tmp_path / "state"
    first = run(basic_suite, python_target(), state)
    second = run(basic_suite, python_target(), state)
    store = RunStore(state)
    a = sorted(store.read_results(first.run_id), key=lambda r: (r.case_id, r.repeat))
    b = sorted(store.read_results(second.run_id), key=lambda r: (r.case_id, r.repeat))
    assert all(r.cache_hit for r in b) and not any(r.cache_hit for r in a)
    assert [comparable(x) for x in a] == [comparable(x) for x in b]
    assert second.totals.spent_usd == 0.0  # nothing re-bought
    assert second.totals.run_cost_usd == pytest.approx(first.totals.run_cost_usd)


def test_no_cache_and_version_change_miss_the_cache(basic_suite: Path, tmp_path: Path) -> None:
    state = tmp_path / "state"
    run(basic_suite, python_target(), state)
    assert run(basic_suite, python_target(), state, use_cache=False).totals.cache_hits == 0
    other = python_target().model_copy(update={"version": "2"})
    assert run(basic_suite, other, state).totals.cache_hits == 0


def test_retries_recover_from_transient_errors(basic_suite: Path, tmp_path: Path) -> None:
    fake_targets.CALLS.clear()
    manifest = run(basic_suite, python_target("fake_targets:flaky", fail_times=2), tmp_path / "s")
    assert manifest.status == "completed" and manifest.totals.errors == 0
    records = RunStore(tmp_path / "s").read_results(manifest.run_id)
    assert {r.attempts for r in records} == {3}


def test_exhausted_retries_become_errors_not_scores(basic_suite: Path, tmp_path: Path) -> None:
    fake_targets.CALLS.clear()
    manifest = run(basic_suite, python_target("fake_targets:flaky", fail_times=5), tmp_path / "s")
    assert manifest.totals.errors == 12
    records = RunStore(tmp_path / "s").read_results(manifest.run_id)
    assert all(r.error == "HTTP 503" and not r.scores for r in records)


def test_callable_exception_is_an_error(basic_suite: Path, tmp_path: Path) -> None:
    manifest = run(basic_suite, python_target("fake_targets:broken"), tmp_path / "s")
    assert manifest.totals.errors == 12
    record = RunStore(tmp_path / "s").read_results(manifest.run_id)[0]
    assert record.error is not None and "ValueError: boom" in record.error


def test_off_contract_output_is_scored_as_failure(basic_suite: Path, tmp_path: Path) -> None:
    manifest = run(basic_suite, python_target("fake_targets:raw_text"), tmp_path / "s")
    assert manifest.totals.errors == 0
    records = RunStore(tmp_path / "s").read_results(manifest.run_id)
    assert all(not r.scores["json_fields"].passed for r in records)


def test_budget_cap_aborts_the_run(basic_suite: Path, tmp_path: Path) -> None:
    manifest = run(
        basic_suite, python_target(cost=0.01), tmp_path / "s", budget_usd=0.035, concurrency=1
    )
    assert manifest.status == "aborted"
    assert manifest.abort_reason is not None and "budget cap reached" in manifest.abort_reason
    assert manifest.totals.spent_usd == pytest.approx(0.04)
    assert manifest.totals.errors == 12 - 4


def test_async_callable(basic_suite: Path, tmp_path: Path) -> None:
    assert (
        run(basic_suite, python_target("fake_targets:classify_async"), tmp_path / "s").status
        == "completed"
    )


def test_shell_target(basic_suite: Path, tmp_path: Path) -> None:
    script = (
        "import json,sys; r=json.load(sys.stdin); i=int(r['input']['text'][1:]);"
        "print(json.dumps({'output': {'label': 'yes' if i % 2 else 'no'}}))"
    )
    target = ShellTarget.model_validate(
        {
            "name": "sh",
            "version": "1",
            "kind": "shell",
            "shell": {"argv": [sys.executable, "-c", script]},
        }
    )
    manifest = run(basic_suite, target, tmp_path / "s")
    assert manifest.status == "completed" and manifest.totals.errors == 0
    records = RunStore(tmp_path / "s").read_results(manifest.run_id)
    assert all(r.scores["json_fields"].passed for r in records)


def test_shell_nonzero_exit_is_error(basic_suite: Path, tmp_path: Path) -> None:
    target = ShellTarget.model_validate(
        {
            "name": "sh",
            "version": "1",
            "kind": "shell",
            "retries": 0,
            "shell": {"argv": [sys.executable, "-c", "import sys; sys.exit(3)"]},
        }
    )
    manifest = run(basic_suite, target, tmp_path / "s")
    assert manifest.totals.errors == 12


def test_http_target_with_mapping_and_secret_header(
    basic_suite: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_TOKEN", "s3cret")
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = json.loads(request.content)
        i = int(body["doc"][1:])
        return httpx.Response(
            200,
            json={
                "result": {"label": "yes" if i % 2 else "no"},
                "usage": {"in": 5, "out": 1, "usd": 0.002},
            },
        )

    target = HttpTarget.model_validate(
        {
            "name": "api",
            "version": "1",
            "kind": "http",
            "http": {
                "url": "http://scriba.local/extract",
                "headers_from_env": {"Authorization": "FAKE_TOKEN"},
                "body": {"doc": "$.input.text"},
                "response": {
                    "output": "$.result",
                    "input_tokens": "$.usage.in",
                    "output_tokens": "$.usage.out",
                    "cost_usd": "$.usage.usd",
                },
            },
        }
    )
    options = RunOptions(state_dir=tmp_path / "s", backoff_base_s=0.001)
    manifest = asyncio.run(
        execute_run(
            load_suite(basic_suite), target, "fp", options, transport=httpx.MockTransport(handler)
        )
    )
    assert manifest.status == "completed" and manifest.totals.errors == 0
    assert seen[0].headers["Authorization"] == "s3cret"
    assert manifest.totals.input_tokens == 60
    raw = (tmp_path / "s" / "runs" / manifest.run_id / "results.jsonl").read_text()
    assert "s3cret" not in raw


def test_http_429_retries_then_errors(basic_suite: Path, tmp_path: Path) -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(429)

    target = HttpTarget.model_validate(
        {
            "name": "api",
            "version": "1",
            "kind": "http",
            "retries": 1,
            "http": {"url": "http://x.local/"},
        }
    )
    suite_dir = write_suite(tmp_path / "one", BASIC_CONFIG, basic_cases(1))
    options = RunOptions(state_dir=tmp_path / "s", backoff_base_s=0.001, repeats=1)
    manifest = asyncio.run(
        execute_run(
            load_suite(suite_dir), target, "fp", options, transport=httpx.MockTransport(handler)
        )
    )
    assert calls["n"] == 2 and manifest.totals.errors == 1


def test_fresh_run_never_replaces_cached_responses(basic_suite: Path, tmp_path: Path) -> None:
    state = tmp_path / "state"
    store = RunStore(state)
    first = run(basic_suite, python_target("fake_targets:drifting"), state)
    fresh = run(basic_suite, python_target("fake_targets:drifting"), state, use_cache=False)
    again = run(basic_suite, python_target("fake_targets:drifting"), state)

    def outputs(manifest: Any) -> list[tuple[str, int, str]]:
        return sorted(
            (r.case_id, r.repeat, json.dumps(r.output)) for r in store.read_results(manifest.run_id)
        )

    assert outputs(fresh) != outputs(first)
    assert outputs(again) == outputs(first)


def test_transient_judge_error_is_retried(basic_suite: Path, tmp_path: Path) -> None:
    from mensura.runner import JudgeOutcome
    from mensura.scorers.base import ScoreResult
    from mensura.targets.runtime import TargetCallError

    failures: dict[str, int] = {}

    async def flaky_judge(case: Any, output: object) -> JudgeOutcome:
        if failures.get(case.id, 0) == 0:  # first call per case: HTTP 500
            failures[case.id] = 1
            raise TargetCallError("HTTP 500", retryable=True)
        return JudgeOutcome(ScoreResult(score=1.0, passed=True, detail="ok"), 0.0001, True)

    options = RunOptions(state_dir=tmp_path / "state", backoff_base_s=0.001, repeats=1)
    manifest = asyncio.run(
        execute_run(load_suite(basic_suite), python_target(), "fp", options, judge=flaky_judge)
    )
    assert manifest.totals.errors == 0
    assert manifest.totals.judge_spent_usd == pytest.approx(4 * 0.0001)


def test_permanent_judge_error_is_an_error_record(basic_suite: Path, tmp_path: Path) -> None:
    from mensura.runner import JudgeOutcome
    from mensura.targets.runtime import TargetCallError

    async def broken_judge(case: Any, output: object) -> JudgeOutcome:
        raise TargetCallError("HTTP 400", retryable=False)

    options = RunOptions(state_dir=tmp_path / "state", backoff_base_s=0.001, repeats=1)
    manifest = asyncio.run(
        execute_run(load_suite(basic_suite), python_target(), "fp", options, judge=broken_judge)
    )
    assert manifest.totals.errors == 4
