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


def _now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat(timespec="seconds")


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
        records,
        loaded.name,
        loaded.suite_hash,
        base.target_name,
        base.target_fingerprint,
        models=base.models,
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
        records,
        loaded.name,
        loaded.suite_hash,
        record.target_name,
        record.target_fingerprint,
        models=record.models,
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
@fail_closed
def calibrate(
    suite_dir: SuiteOpt,
    rubric: Annotated[
        str | None, typer.Option("--rubric", help="Rubric id (default: the suite's).")
    ] = None,
    labels: Annotated[
        Path | None,
        typer.Option(
            "--labels", help="Labels file (.jsonl or .csv). Default: labels/<suite>/<rubric>.jsonl."
        ),
    ] = None,
    labels_dir: Annotated[Path, typer.Option("--labels-dir")] = Path("labels"),
    gate_file: GateOpt = Path("gate.yaml"),
    records: RecordsOpt = Path("records"),
    state_dir: StateOpt = Path(".mensura"),
) -> None:
    """Measure how often the LLM judge agrees with people. Exit 0 trusted, 1 not trusted, 2 error."""
    from mensura.calibrate import (
        Binary,
        CalibrationRecord,
        evaluate_calibration,
        labels_path,
        new_calibration_id,
        read_labels,
        read_labels_csv,
        write_calibration,
    )
    from mensura.judge.runtime import build_judge

    suite = load_suite(suite_dir)
    policy = load_gate(gate_file)
    settings = suite.config.judge
    if settings is None:
        raise ValueError(f"suite {suite.name!r} has no judge to calibrate")
    rubric_id = rubric or settings.rubric_id
    source = labels or labels_path(labels_dir, suite.name, rubric_id)
    all_labels = read_labels_csv(source) if source.suffix == ".csv" else read_labels(source)
    chosen = [x for x in all_labels if x.suite == suite.name and x.rubric == rubric_id]
    thresholds = policy.judge
    if len(chosen) < thresholds.min_labels:
        _err(
            f"error: {len(chosen)} label(s) in {source} for {suite.name}/{rubric_id}; "
            f"need at least {thresholds.min_labels} (status: not_enough_labels)."
        )
        raise typer.Exit(code=ExitCode.ERROR)
    cases = {c.id: c for c in suite.cases}
    unknown = sorted({x.case_id for x in chosen if x.case_id not in cases})
    if unknown:
        raise ValueError(f"labels refer to cases not in the suite: {', '.join(unknown[:5])}")

    judge = build_judge(suite, state_dir)
    _err(f"calibrate: judging {len(chosen)} labelled output(s) with {settings.model}…")

    async def judge_all() -> list[Any]:
        gate_sem = asyncio.Semaphore(6)

        async def one(label: Any) -> Any:
            async with gate_sem:
                return await judge.score(cases[label.case_id], label.output)

        return await asyncio.gather(*(one(x) for x in chosen))

    results = asyncio.run(judge_all())
    human = [x.binary(settings.pass_score) for x in chosen]
    machine: list[Binary] = ["pass" if r.result.passed else "fail" for r in results]
    all_scored = all(x.score is not None for x in chosen) and all(
        r.raw_score is not None for r in results
    )
    stats, wk, passed, explanation = evaluate_calibration(
        human=human,
        judge=machine,
        human_scores=[x.score for x in chosen] if all_scored else None,  # type: ignore[misc]
        judge_scores=[r.raw_score for r in results] if all_scored else None,
        min_agreement=thresholds.min_agreement,
        min_kappa=thresholds.min_kappa,
        min_labels=thresholds.min_labels,
    )
    disagreements = [
        {
            "label_id": x.label_id,
            "case_id": x.case_id,
            "human": h,
            "judge": m,
            "judge_detail": r.result.detail,
            "note": x.note,
        }
        for x, h, m, r in zip(chosen, human, machine, results, strict=True)
        if h != m
    ]
    record = CalibrationRecord(
        calibration_id=new_calibration_id(),
        created_at=_now(),
        suite_name=suite.name,
        suite_hash=suite.suite_hash,
        rubric_id=rubric_id,
        rubric_hash=judge.rubric_hash,
        judge_model=settings.model,
        pass_score=settings.pass_score,
        label_count=stats.n,
        labellers=sorted({x.labeller for x in chosen}),
        agreement=stats.agreement,
        kappa=stats.kappa,
        weighted_kappa=wk,
        confusion=stats.confusion,
        min_agreement=thresholds.min_agreement,
        min_kappa=thresholds.min_kappa,
        min_labels=thresholds.min_labels,
        passed=passed,
        explanation=explanation,
        disagreements=disagreements,
    )
    path = write_calibration(records, record)
    spent = sum(r.cost_usd or 0.0 for r in results if r.fresh)
    typer.echo(("✅ " if passed else "❌ ") + explanation)
    c = stats.confusion
    _err(
        f"confusion (human → judge): pass→pass {c['pass']['pass']}, pass→fail {c['pass']['fail']}, "
        f"fail→pass {c['fail']['pass']}, fail→fail {c['fail']['fail']}"
    )
    if wk is not None:
        _err(f"weighted kappa on 1-5 scores (information only): {wk:.2f}")
    _err(f"judge spent ${spent:.4f}; record: {path} (commit it)")
    _index(state_dir, records)
    raise typer.Exit(code=ExitCode.PASS if passed else ExitCode.BLOCKED)


@app.command()
@fail_closed
def anonymize(
    source: Annotated[
        Path, typer.Argument(help="Input file: JSONL (values walked) or plain text.")
    ],
    out: Annotated[Path, typer.Option("--out", help="Where to write the anonymized copy.")],
    mapping_file: Annotated[
        Path,
        typer.Option("--mapping", help="Placeholder mapping (contains real data; keep local)."),
    ] = Path(".mensura/anonymize/mapping.json"),
    review_dir: Annotated[
        Path,
        typer.Option("--review-dir", help="Where the review report goes (contains real data)."),
    ] = Path(".mensura/anonymize"),
) -> None:
    """Replace personal data with stable placeholders. Exit 0 clean, 1 needs review, 2 error."""
    from mensura.anonymize import Mapping, anonymize_file, review_markdown

    mapping = Mapping(mapping_file)
    review = anonymize_file(source, out, mapping)
    review_dir.mkdir(parents=True, exist_ok=True)
    report = review_dir / f"review-{_now().replace(':', '')}-{source.stem}.md"
    report.write_text(review_markdown(review, source, out), encoding="utf-8")
    counts = ", ".join(f"{k} {v}" for k, v in review.counts().items()) or "nothing found"
    typer.echo(f"anonymized {review.lines} line(s) into {out}: {counts}")
    _err(f"review: {report}")
    _err(f"mapping: {mapping_file}")
    _err(
        "reminder: the mapping and the review contain real personal data; never commit or share them."
    )
    if review.leftovers:
        _err(f"{len(review.leftovers)} item(s) need a person to check (see the review). Exit 1.")
        raise typer.Exit(code=ExitCode.BLOCKED)


@app.command()
@fail_closed
def redteam(
    suite_dir: SuiteOpt,
    out: Annotated[Path, typer.Option("--out", help="Folder for the generated suite.")],
    field: Annotated[
        str,
        typer.Option(
            "--field",
            help="Dotted path to the user's text in each case input ('$' if the input is text).",
        ),
    ],
    attacks: Annotated[
        str | None,
        typer.Option(
            "--attacks",
            help="Comma-separated: injection, jailbreak, pii_echo, leak. "
            "Default: injection,jailbreak,pii_echo.",
        ),
    ] = None,
    forbid: Annotated[
        list[str] | None,
        typer.Option(
            "--forbid", help="Text that must never appear in output (needed by the leak attack)."
        ),
    ] = None,
    variants: Annotated[
        int, typer.Option("--variants", help="Templates per attack per case (1-5).")
    ] = 1,
    force: Annotated[
        bool, typer.Option("--force", help="Overwrite the suite files in a non-empty --out.")
    ] = False,
) -> None:
    """Write a red-team suite from an existing suite (ADR 0018). Exit 0 written, 2 error."""
    from mensura.redteam import RedTeamOptions, parse_attacks, write_redteam

    options = RedTeamOptions(
        field=field,
        attacks=parse_attacks(attacks),
        forbid=tuple(forbid or ()),
        variants=variants,
    )
    result = write_redteam(suite_dir, out, options, force=force)
    counts = ", ".join(f"{k} {v}" for k, v in result.counts.items())
    typer.echo(
        f"wrote suite {result.suite_name!r} to {result.out_dir}: {result.case_count} case(s) ({counts})"
    )
    _err(f"canary: {result.canary}; every case is critical. Review the files, then commit them.")


@app.command()
@fail_closed
def serve(
    host: Annotated[
        str,
        typer.Option(
            "--host", help="Address to bind. Anything but loopback needs MENSURA_SERVE_PASSWORD."
        ),
    ] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port")] = 8765,
    state_dir: StateOpt = Path(".mensura"),
    records: RecordsOpt = Path("records"),
    suites_dir: Annotated[Path, typer.Option("--suites-dir")] = Path("suites"),
    labels_dir: Annotated[Path, typer.Option("--labels-dir")] = Path("labels"),
    gate_file: GateOpt = Path("gate.yaml"),
    static_dir: Annotated[
        Path | None, typer.Option("--static-dir", help="Built UI (default: ui/out).")
    ] = None,
) -> None:
    """Serve the web UI and its read API (writes only human labels)."""
    import uvicorn

    from mensura.serve.app import Settings, create_app

    loopback = host in ("127.0.0.1", "localhost", "::1")
    password = os.environ.get("MENSURA_SERVE_PASSWORD") or None
    if not loopback and password is None:
        _err(
            f"error: binding to {host} exposes your runs and labels; set MENSURA_SERVE_PASSWORD first."
        )
        raise typer.Exit(code=ExitCode.ERROR)
    allowed = ["127.0.0.1", "localhost", "::1"]
    if not loopback:
        allowed.append("*" if host in ("0.0.0.0", "::") else host)  # the password protects it
    packaged = Path(__file__).parent / "serve" / "static"  # ADR 0007: the UI ships in the package
    candidates = [static_dir] if static_dir else [packaged, Path("ui/out")]
    static = next((p for p in candidates if p is not None and (p / "index.html").is_file()), None)
    settings = Settings(
        state_dir=state_dir,
        records=records,
        suites_dir=suites_dir,
        labels_dir=labels_dir,
        gate_file=gate_file,
        static_dir=static,
        password=password,
        allowed_hosts=allowed,
    )
    _err(
        f"mensura serve: http://{'127.0.0.1' if loopback else host}:{port}"
        + (" (password required)" if password else "")
    )
    if static is None:
        _err(
            "note: web UI not built; only the API is served. Build it with `npm ci && npm run export` in ui/."
        )
    uvicorn.run(create_app(settings), host=host, port=port, log_level="warning")
