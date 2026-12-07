"""Render a ComparisonReport as Markdown, HTML and JSON."""

from __future__ import annotations

import json
from pathlib import Path

from jinja2 import Environment, PackageLoader, select_autoescape

from mensura.compare import ComparisonReport
from mensura.runs import write_json_atomic

ICON = {"PASS": "✅", "BLOCKED": "❌", "ERROR": "⚠️"}


def _fmt(value: float | None, spec: str = ".3f", suffix: str = "") -> str:
    return "n/a" if value is None else f"{value:{spec}}{suffix}"


def _usd(value: float | None) -> str:
    return "not reported" if value is None else f"${value:.6f}"


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:+.0f}%"


def first_line(report: ComparisonReport) -> str:
    """Verdict first; an uncalibrated judge is announced in the same first line (ADR 0005)."""
    body = report.headline.split(": ", 1)[1] if ": " in report.headline else report.headline
    line = f"{ICON[report.verdict]} **{report.verdict}**: {body}"
    if report.judge.state in ("uncalibrated", "stale"):
        line = "⚠️ **Judge not calibrated, not used for blocking.** " + line
    return line


def to_markdown(report: ComparisonReport, report_url: str | None = None) -> str:
    b, c = report.baseline, report.candidate
    lines = [f"### Mensura: {report.suite_name}", "", first_line(report), ""]
    if report.judge_line:
        lines += [f"> {report.judge_line}", ""]
    reasons = [r for r in report.reasons if r.severity in ("error", "block")]
    if reasons:
        lines += ["**Why:**"] + [f"- {r.message}" for r in reasons] + [""]
    lines += [
        "| | Baseline | Candidate |",
        "|---|---|---|",
        f"| Version | `{b.target_name}@{b.target_version}` | `{c.target_name}@{c.target_version}` |",
        f"| Main score (0 to 1, higher is better) | {_fmt(b.mean_score)} | {_fmt(c.mean_score)} |",
        f"| Repeats passing | {_fmt(b.pass_rate, '.0%')} | {_fmt(c.pass_rate, '.0%')} |",
        f"| Cost per call | {_usd(b.mean_cost_per_call_usd)} | {_usd(c.mean_cost_per_call_usd)} ({_pct(report.cost_change_pct)}) |",
        f"| 95th-percentile latency | {_fmt(b.latency_p95_ms, '.0f', ' ms')} | {_fmt(c.latency_p95_ms, '.0f', ' ms')} ({_pct(report.latency_p95_change_pct)}) |",
        f"| Errors | {b.errors} | {c.errors} |",
        "",
    ]
    if report.difference is not None:
        d = report.difference
        lines.append(
            f"**Change in main score:** {d.mean:+.3f}. With 95% confidence the true change is between "
            f"{d.low:+.3f} and {d.high:+.3f}. Mensura blocks when that range reaches below {-report.tolerance:+.3f}."
        )
    if report.noise_floor is not None:
        n = report.noise_floor.difference
        lines.append(
            f"**Noise floor (the same version compared with itself):** {n.low:+.3f} to {n.high:+.3f} "
            f"({report.noise_floor.measurements} measurement(s), latest {report.noise_floor.created_at[:10]})."
        )
    else:
        lines.append("**Noise floor:** not measured yet.")
    lines.append(
        "**Critical cases:** "
        + (
            "all passed."
            if not report.critical_failures
            else f"failed: {', '.join(f'`{x}`' for x in report.critical_failures)}."
        )
    )
    lines.append("")
    if report.warnings:
        lines += ["**Warnings:**"] + [f"- {w}" for w in report.warnings] + [""]
    worse = sorted(
        (r for r in report.cases if r.difference is not None and r.difference < 0),
        key=lambda r: r.difference or 0,
    )
    if worse:
        lines += [
            f"<details><summary>{len(worse)} case(s) got worse</summary>",
            "",
            "| Case | Baseline | Candidate | Tags |",
            "|---|---|---|---|",
        ]
        for row in worse[:15]:
            crit = " (critical)" if row.critical else ""
            lines.append(
                f"| `{row.case_id}`{crit} | {_fmt(row.baseline_score, '.2f')} | {_fmt(row.candidate_score, '.2f')} | {', '.join(row.tags)} |"
            )
        if len(worse) > 15:
            lines.append(f"| … {len(worse) - 15} more in the full report | | | |")
        lines += ["", "</details>", ""]
    footer = f"Runs `{b.run_id}` → `{c.run_id}` · comparison `{report.comparison_id}`"
    if report_url:
        footer += f" · [full report]({report_url.rstrip('/')}/comparisons/{report.comparison_id})"
    lines.append(f"<sub>{footer}</sub>")
    return "\n".join(lines) + "\n"


_env = Environment(
    loader=PackageLoader("mensura.reports", "templates"), autoescape=select_autoescape(["html"])
)
_env.filters["fmt"] = _fmt
_env.filters["usd"] = _usd
_env.filters["pct"] = _pct
_env.filters["tojson_pretty"] = lambda v: json.dumps(v, indent=2, ensure_ascii=False, default=str)


def to_html(report: ComparisonReport) -> str:
    tags = sorted({t for row in report.cases for t in row.tags})
    return _env.get_template("comparison.html.j2").render(
        r=report, first_line=first_line(report), tags=tags
    )


def write_reports(
    report: ComparisonReport, out_dir: str | Path, report_url: str | None = None
) -> Path:
    folder = Path(out_dir) / report.comparison_id
    folder.mkdir(parents=True, exist_ok=True)
    write_json_atomic(folder / "report.json", report.model_dump(mode="json"))
    (folder / "report.md").write_text(to_markdown(report, report_url), encoding="utf-8")
    (folder / "report.html").write_text(to_html(report), encoding="utf-8")
    return folder
