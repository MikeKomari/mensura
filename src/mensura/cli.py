"""Command-line entry point. Exit codes: 0 pass, 1 blocked, 2 error (ADR 0002).

Every command catches unexpected exceptions and exits 2, so a crash can never look like a pass.
"""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Callable
from functools import wraps
from pathlib import Path
from typing import Annotated, Any

import typer

from mensura import __version__
from mensura.compare import ComparisonReport, JudgeStatus, compare
from mensura.exit_codes import ExitCode
from mensura.gate import GateConfig, load_gate
from mensura.noise import find_noise_floor, record_from_report, write_noise_record
from mensura.reports.render import first_line, write_reports
from mensura.runner import RunOptions, execute_run
from mensura.runs import Manifest, RunStore
from mensura.stats import false_block_rate
from mensura.suite import Suite, load_suite
from mensura.targets.config import load_target

app = typer.Typer(
    name="mensura",
    help="Is the new version actually better, or did we just change it?",
    no_args_is_help=True,
    pretty_exceptions_enable=False,
)

SuiteOpt = Annotated[Path, typer.Option("--suite", help="Suite folder (suite.yaml + cases.jsonl).")]
StateOpt = Annotated[Path, typer.Option("--state-dir", help="Local state: runs, cache, reports.")]
GateOpt = Annotated[Path, typer.Option("--gate", help="Gate policy file.")]
RecordsOpt = Annotated[
    Path, typer.Option("--records", help="Committed records (noise, calibration).")
]


def _err(message: str) -> None:
    typer.echo(message, err=True)


def fail_closed[F: Callable[..., Any]](func: F) -> F:
    @wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return func(*args, **kwargs)
        except typer.Exit:
            raise
        except Exception as exc:
            _err(f"error: {exc}")
            raise typer.Exit(code=ExitCode.ERROR) from exc

    return wrapper  # type: ignore[return-value]


def _ensure_import_path() -> None:
    """Python targets are imported relative to the working directory."""
    cwd = os.getcwd()
    if cwd not in sys.path:
        sys.path.insert(0, cwd)


def _judge_status(suite: Suite, gate: GateConfig, records: Path) -> JudgeStatus:
    from mensura.judge.status import judge_status

    return judge_status(suite, gate, records)


def _run(
    suite: Suite,
    target_file: Path,
    state_dir: Path,
    *,
    use_cache: bool,
    budget: float | None,
    repeats: int | None,
    label: str,
) -> Manifest:
    _ensure_import_path()
    target, fingerprint = load_target(target_file)
    judge_fn, judge_model, rubric_hash = None, None, None
    if suite.config.judge is not None:
        from mensura.judge.runtime import make_judge

        judge_fn, judge_model, rubric_hash = make_judge(suite, state_dir, use_cache=use_cache)
    _err(
        f"{label}: running {target.name}@{target.version} on {suite.name} ({len(suite.cases)} cases)…"
    )
    options = RunOptions(
        state_dir=state_dir, use_cache=use_cache, budget_usd=budget, repeats=repeats
    )
    manifest = asyncio.run(
        execute_run(
            suite,
            target,
            fingerprint,
            options,
            judge=judge_fn,
            judge_model=judge_model,
            rubric_hash=rubric_hash,
        )
    )
    t = manifest.totals
    _err(
        f"{label}: run {manifest.run_id} {manifest.status}: {t.calls} calls, {t.cache_hits} from cache, "
        f"{t.errors} errors, spent ${t.spent_usd:.4f}"
        + (f" ({manifest.abort_reason})" if manifest.abort_reason else "")
    )
    return manifest


def _index(state_dir: Path, records: Path) -> None:
    from mensura.index import refresh_index

    try:
        refresh_index(state_dir, records)
    except Exception as exc:  # the index is a convenience for the UI; never affects the verdict
        _err(f"warning: run index not updated: {exc}")


def _finish(
    report: ComparisonReport, state_dir: Path, report_url: str | None, markdown_out: Path | None
) -> None:
    folder = write_reports(report, state_dir / "comparisons", report_url)
    if markdown_out is not None:
        markdown_out.parent.mkdir(parents=True, exist_ok=True)
        markdown_out.write_text(
            (folder / "report.md").read_text(encoding="utf-8"), encoding="utf-8"
        )
    typer.echo(first_line(report).replace("**", ""))
    for reason in report.reasons:
        if reason.severity != "warn":
            _err(f"  - {reason.message}")
    _err(f"reports: {folder}")


@app.command()
def version() -> None:
    """Print the Mensura version."""
    typer.echo(__version__)


@app.command()
@fail_closed
def run(
    suite: SuiteOpt,
    target: Annotated[Path, typer.Option("--target", help="Target file (targets/*.yaml).")],
    state_dir: StateOpt = Path(".mensura"),
    gate: GateOpt = Path("gate.yaml"),
    records: RecordsOpt = Path("records"),
    no_cache: Annotated[
        bool, typer.Option("--no-cache", help="Call the target even when a cached response exists.")
    ] = False,
    budget_usd: Annotated[
        float | None, typer.Option("--budget-usd", help="Abort the run when spend reaches this.")
    ] = None,
    repeats: Annotated[int | None, typer.Option("--repeats", min=1, max=20)] = None,
) -> None:
    """Run a target on a suite. Exits 0 when the run completed, 2 otherwise."""
    loaded = load_suite(suite)
    budget = (
        budget_usd
        if budget_usd is not None
        else (load_gate(gate).budget_usd_per_run if gate.is_file() else None)
    )
    manifest = _run(
        loaded,
        target,
        state_dir,
        use_cache=not no_cache,
        budget=budget,
        repeats=repeats,
        label="run",
    )
    _index(state_dir, records)
    typer.echo(manifest.run_id)
    if manifest.status != "completed":
        raise typer.Exit(code=ExitCode.ERROR)


@app.command(name="compare")
@fail_closed
def compare_cmd(
    suite: SuiteOpt,
    baseline: Annotated[
        Path | None, typer.Option("--baseline", help="Baseline target file (runs it).")
    ] = None,
    candidate: Annotated[
        Path | None, typer.Option("--candidate", help="Candidate target file (runs it).")
    ] = None,
    baseline_run: Annotated[
        str | None, typer.Option("--baseline-run", help="Use an existing run id.")
    ] = None,
    candidate_run: Annotated[
        str | None, typer.Option("--candidate-run", help="Use an existing run id.")
    ] = None,
    state_dir: StateOpt = Path(".mensura"),
    gate: GateOpt = Path("gate.yaml"),
    records: RecordsOpt = Path("records"),
    no_cache: Annotated[bool, typer.Option("--no-cache")] = False,
    report_url: Annotated[
        str | None,
        typer.Option(
            "--report-url",
            envvar="MENSURA_REPORT_URL",
            help="Base URL of `mensura serve` for links.",
        ),
    ] = None,
    markdown_out: Annotated[
        Path | None, typer.Option("--markdown-out", help="Also write the Markdown summary here.")
    ] = None,
) -> None:
    """Compare baseline and candidate and apply the gate. Exits 0 pass, 1 blocked, 2 error."""
    if (baseline is None) == (baseline_run is None) or (candidate is None) == (
        candidate_run is None
    ):
        raise typer.BadParameter(
            "give exactly one of --baseline/--baseline-run and one of --candidate/--candidate-run"
        )
    loaded = load_suite(suite)
    policy = load_gate(gate)
    store = RunStore(state_dir)
    judge = _judge_status(loaded, policy, records)

    def side(target_file: Path | None, run_id: str | None, label: str) -> Manifest:
        if run_id is not None:
            return store.read_manifest(run_id)
        assert target_file is not None
        return _run(
            loaded,
            target_file,
            state_dir,
            use_cache=not no_cache,
            budget=policy.budget_usd_per_run,
            repeats=None,
            label=label,
        )

    base = side(baseline, baseline_run, "baseline")
    cand = side(candidate, candidate_run, "candidate")
    noise = find_noise_floor(
        records, loaded.name, loaded.suite_hash, base.target_name, base.target_fingerprint
    )
    report = compare(
        loaded,
        base,
        store.read_results(base.run_id),
        cand,
        store.read_results(cand.run_id),
        policy,
        judge=judge,
        noise=noise,
    )
    _finish(report, state_dir, report_url, markdown_out)
    _index(state_dir, records)
    raise typer.Exit(
        code={"PASS": ExitCode.PASS, "BLOCKED": ExitCode.BLOCKED, "ERROR": ExitCode.ERROR}[
            report.verdict
        ]
    )


@app.command()
@fail_closed
def noise(
    suite: SuiteOpt,
    target: Annotated[Path, typer.Option("--target", help="The baseline target to measure.")],
    state_dir: StateOpt = Path(".mensura"),
    gate: GateOpt = Path("gate.yaml"),
    records: RecordsOpt = Path("records"),
) -> None:
    """Run the baseline against itself (A/A) to measure the noise floor.

    Run A may use the cache; run B always makes fresh calls, or it would measure zero noise.
    Writes records/noise/<suite>/<id>.json; commit it so CI can read it.
    """
    loaded = load_suite(suite)
    policy = load_gate(gate)
    store = RunStore(state_dir)
    run_a = _run(
        loaded,
        target,
        state_dir,
        use_cache=True,
        budget=policy.budget_usd_per_run,
        repeats=None,
        label="A",
    )
    run_b = _run(
        loaded,
        target,
        state_dir,
        use_cache=False,
        budget=policy.budget_usd_per_run,
        repeats=None,
        label="B (fresh)",
    )
    judge = _judge_status(loaded, policy, records)
    report = compare(
        loaded,
        run_a,
        store.read_results(run_a.run_id),
        run_b,
        store.read_results(run_b.run_id),
        policy,
        judge=judge,
    )
    _finish(report, state_dir, None, None)
    if report.verdict == "ERROR" or report.difference is None:
        raise typer.Exit(code=ExitCode.ERROR)
    record = record_from_report(report)
    path = write_noise_record(records, record)
    d = record.difference
    typer.echo(
        f"noise floor: mean {d.mean:+.4f}, 95% range {d.low:+.4f} to {d.high:+.4f}; "
        f"smallest detectable change {record.minimum_detectable_change:.4f}"
    )
    pooled = find_noise_floor(
        records, loaded.name, loaded.suite_hash, record.target_name, record.target_fingerprint
    )
    assert pooled is not None
    typer.echo(
        f"recommended tolerance (ADR 0016): at least {pooled.recommended_tolerance:.3f} "
        f"(most conservative of {pooled.measurements} A/A measurement(s))"
    )
    if policy.tolerance < pooled.recommended_tolerance:
        rate = false_block_rate(policy.tolerance, pooled.standard_error, policy.confidence)
        _err(
            f"warning: gate.yaml tolerance {policy.tolerance} is below the recommendation; an unchanged "
            f"version would be blocked about {rate:.0%} of the time or more."
        )
    _err(f"record: {path} (commit it)")
    if pooled.measurements < 3:
        _err("note: measure at least 3 times; a single A/A run can miss rare variation.")
    _index(state_dir, records)


@app.command()
def calibrate() -> None:
    """Measure LLM-judge agreement with human labels."""
    _err("mensura calibrate: not built yet (exit 2).")
    raise typer.Exit(code=ExitCode.ERROR)


@app.command()
def anonymize() -> None:
    """Replace personal data with consistent placeholders."""
    _err("mensura anonymize: not built yet (exit 2).")
    raise typer.Exit(code=ExitCode.ERROR)


@app.command()
def serve() -> None:
    """Serve the web UI and its read API."""
    _err("mensura serve: not built yet (exit 2).")
    raise typer.Exit(code=ExitCode.ERROR)
