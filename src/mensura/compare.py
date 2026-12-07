"""Compare a baseline run with a candidate run and decide (ADR 0001, 0002, 0010-0013)."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from mensura import __version__
from mensura.gate import GateConfig, Reason, Verdict, verdict_of
from mensura.providers.base import model_family
from mensura.runs import Manifest, RepeatRecord, time_id
from mensura.scorers.base import ScoreResult
from mensura.scoring import JUDGE, combine, has_trusted_metric, metric_value
from mensura.stats import MDE_FACTOR, Interval, PairedResult, false_block_rate, paired_bootstrap
from mensura.suite import Suite

JudgeState = Literal["not_used", "calibrated", "uncalibrated", "stale"]


class JudgeStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: JudgeState = "not_used"
    model: str | None = None
    calibration_id: str | None = None
    agreement: float | None = None
    kappa: float | None = None
    label_count: int | None = None
    explanation: str = ""

    @property
    def trusted(self) -> bool:
        return self.state == "calibrated"


class NoiseFloor(BaseModel):
    model_config = ConfigDict(frozen=True)

    noise_id: str
    created_at: str
    difference: Interval
    standard_error: float
    recommended_tolerance: float
    exact_baseline: bool
    measurements: int = 1
    """True when measured on the same target fingerprint as this baseline."""


class RepeatView(BaseModel):
    repeat: int
    output: Any = None
    error: str | None = None
    metric: float | None = None
    passed: bool | None = None
    scores: dict[str, ScoreResult] = Field(default_factory=dict)
    latency_ms: float | None = None
    cost_usd: float | None = None
    cache_hit: bool = False


class CaseRow(BaseModel):
    case_id: str
    tags: list[str]
    critical: bool
    input: Any
    expected: Any
    baseline_score: float | None
    candidate_score: float | None
    difference: float | None
    baseline_failed_repeats: int
    candidate_failed_repeats: int
    critical_failed: bool
    errored: bool
    baseline: list[RepeatView]
    candidate: list[RepeatView]

    @property
    def change(self) -> str:
        if self.difference is None:
            return "error"
        if self.difference > 1e-9:
            return "better"
        if self.difference < -1e-9:
            return "worse"
        return "unchanged"


class SideSummary(BaseModel):
    run_id: str
    target_name: str
    target_version: str
    target_fingerprint: str
    status: str
    repeats: int
    errors: int
    error_rate: float
    mean_score: float | None
    pass_rate: float | None
    mean_cost_per_call_usd: float | None
    cost_reported_share: float
    latency_p95_ms: float | None
    models: list[str]
    spent_usd: float


class ComparisonReport(BaseModel):
    comparison_id: str
    created_at: str
    mensura_version: str
    verdict: Verdict
    headline: str
    judge_line: str | None
    reasons: list[Reason]
    warnings: list[str]
    suite_name: str
    suite_hash: str
    primary_metric: str
    tolerance: float
    difference: Interval | None
    standard_error: float | None
    minimum_detectable_change: float | None
    bootstrap_method: str | None
    noise_floor: NoiseFloor | None
    critical_failures: list[str]
    cost_change_pct: float | None
    latency_p95_change_pct: float | None
    judge: JudgeStatus
    baseline: SideSummary
    candidate: SideSummary
    gate: GateConfig
    cases: list[CaseRow]


def _new_id() -> str:
    return "cmp-" + time_id()


def _pct_change(base: float | None, cand: float | None) -> float | None:
    if base is None or cand is None or base == 0:
        return None
    return (cand - base) / base * 100.0


def _side(
    manifest: Manifest, records: list[RepeatRecord], views: dict[str, list[RepeatView]]
) -> SideSummary:
    ok = [r for r in records if r.error is None]
    metrics = [v.metric for vs in views.values() for v in vs if v.metric is not None]
    passes = [v.passed for vs in views.values() for v in vs if v.passed is not None]
    costs = [r.cost_usd for r in ok if r.cost_usd is not None]
    latencies = [r.latency_ms for r in ok if r.latency_ms is not None]
    return SideSummary(
        run_id=manifest.run_id,
        target_name=manifest.target_name,
        target_version=manifest.target_version,
        target_fingerprint=manifest.target_fingerprint,
        status=manifest.status,
        repeats=manifest.repeats,
        errors=len(records) - len(ok),
        error_rate=(len(records) - len(ok)) / len(records) if records else 1.0,
        mean_score=float(np.mean(metrics)) if metrics else None,
        pass_rate=float(np.mean(passes)) if passes else None,
        mean_cost_per_call_usd=float(np.mean(costs)) if costs and len(costs) == len(ok) else None,
        cost_reported_share=len(costs) / len(ok) if ok else 0.0,
        latency_p95_ms=float(np.percentile(latencies, 95)) if latencies else None,
        models=manifest.models,
        spent_usd=manifest.totals.spent_usd,
    )


def _views(
    suite: Suite, records: list[RepeatRecord], use_judge: bool, can_score: bool
) -> dict[str, list[RepeatView]]:
    out: dict[str, list[RepeatView]] = defaultdict(list)
    for r in sorted(records, key=lambda x: (x.case_id, x.repeat)):
        metric: float | None = None
        passed: bool | None = None
        if r.error is None and can_score:
            combined = combine(suite.config, r.scores, use_judge)
            metric = metric_value(suite.config, r.scores, use_judge)
            passed = combined.passed
        out[r.case_id].append(
            RepeatView(
                repeat=r.repeat,
                output=r.output,
                error=r.error,
                metric=metric,
                passed=passed,
                scores=r.scores,
                latency_ms=r.latency_ms,
                cost_usd=r.cost_usd,
                cache_hit=r.cache_hit,
            )
        )
    return out


def _critical_failed(views: list[RepeatView], policy: str) -> bool:
    failed = sum(1 for v in views if v.passed is not True)  # errors count as failures
    if policy == "all":
        return failed > 0
    return failed * 2 >= len(views)


def judge_line(judge: JudgeStatus) -> str | None:
    if judge.state == "not_used":
        return None
    if judge.trusted:
        return (
            f"Judge calibrated ({judge.agreement:.0%} agreement, kappa {judge.kappa:.2f}, "
            f"{judge.label_count} labels): judge scores count toward the verdict."
        )
    return f"Judge not calibrated: judge scores were NOT used for blocking. {judge.explanation}".strip()


def compare(
    suite: Suite,
    baseline: Manifest,
    baseline_records: list[RepeatRecord],
    candidate: Manifest,
    candidate_records: list[RepeatRecord],
    gate: GateConfig,
    *,
    judge: JudgeStatus | None = None,
    noise: NoiseFloor | None = None,
) -> ComparisonReport:
    """Build the full comparison and verdict. Never raises for bad inputs: they become ERROR."""
    judge = judge or JudgeStatus()
    use_judge = judge.trusted
    reasons: list[Reason] = []
    warnings: list[str] = []

    def error(code: str, message: str) -> None:
        reasons.append(Reason(code=code, severity="error", message=message))

    # 1. Inputs we can trust (ADR 0002, 0003, 0011, 0013).
    for name, m in (("baseline", baseline), ("candidate", candidate)):
        if m.status != "completed":
            error(
                "run_not_completed",
                f"The {name} run {m.run_id} did not complete ({m.status}: {m.abort_reason or 'no reason recorded'}).",
            )
        if m.suite_hash != suite.suite_hash:
            error(
                "suite_changed",
                f"The {name} run used a different version of the suite. Re-run it on the current suite.",
            )
    case_ids = {c.id for c in suite.cases}
    for name, records, m in (
        ("baseline", baseline_records, baseline),
        ("candidate", candidate_records, candidate),
    ):
        seen: dict[str, int] = defaultdict(int)
        for r in records:
            seen[r.case_id] += 1
        if set(seen) != case_ids or any(n != m.repeats for n in seen.values()):
            error(
                "incomplete_results",
                f"The {name} run does not have exactly {m.repeats} results for every case.",
            )
    if suite.config.judge is not None and not judge.trusted:
        warnings.append(
            "The judge is not calibrated, so its scores are shown but not used for blocking."
        )
    can_score = has_trusted_metric(suite.config, use_judge)
    if not can_score:
        error(
            "no_trusted_metric",
            "Only the uncalibrated judge scores this suite, so there is no trusted measurement (ADR 0013). Calibrate the judge first.",
        )

    base_views = _views(suite, baseline_records, use_judge, can_score)
    cand_views = _views(suite, candidate_records, use_judge, can_score)
    base_side = _side(baseline, baseline_records, base_views)
    cand_side = _side(candidate, candidate_records, cand_views)
    for name, side in (("baseline", base_side), ("candidate", cand_side)):
        if side.error_rate > gate.max_error_rate:
            error(
                "errors",
                f"{side.errors} of the {name}'s calls failed with errors ({side.error_rate:.0%}; allowed {gate.max_error_rate:.0%}). Missing results are not evidence of a pass.",
            )

    # 2. Per-case rows and the paired differences.
    rows: list[CaseRow] = []
    diffs: list[float] = []
    for case in suite.cases:
        bv, cv = base_views.get(case.id, []), cand_views.get(case.id, [])
        b_metrics = [v.metric for v in bv if v.metric is not None]
        c_metrics = [v.metric for v in cv if v.metric is not None]
        b_score = float(np.mean(b_metrics)) if b_metrics else None
        c_score = float(np.mean(c_metrics)) if c_metrics else None
        diff = c_score - b_score if b_score is not None and c_score is not None else None
        if diff is not None:
            diffs.append(diff)
        rows.append(
            CaseRow(
                case_id=case.id,
                tags=case.tags,
                critical=case.critical,
                input=case.input,
                expected=case.expected,
                baseline_score=b_score,
                candidate_score=c_score,
                difference=diff,
                baseline_failed_repeats=sum(1 for v in bv if v.passed is not True),
                candidate_failed_repeats=sum(1 for v in cv if v.passed is not True),
                critical_failed=case.critical
                and can_score
                and _critical_failed(cv, gate.critical_policy),
                errored=any(v.error for v in bv + cv),
                baseline=bv,
                candidate=cv,
            )
        )

    paired: PairedResult | None = None
    if can_score and diffs and not any(r.severity == "error" for r in reasons):
        if len(diffs) != len(suite.cases):
            error(
                "unpaired_cases",
                "Some cases have no usable result on one side, so they cannot be paired.",
            )
        else:
            paired = paired_bootstrap(
                diffs,
                confidence=gate.confidence,
                resamples=gate.bootstrap_resamples,
                seed=gate.seed,
                method=gate.bootstrap_method,
            )

    # 3. Critical cases (ADR 0010).
    critical_failures = [r.case_id for r in rows if r.critical_failed]
    if critical_failures and can_score:
        reasons.append(
            Reason(
                code="critical_failed",
                severity="block",
                message=f"{len(critical_failures)} critical case(s) failed: {', '.join(critical_failures)}. A critical case blocks on its own, whatever the average says.",
                summary=f"{len(critical_failures)} critical case{'s' if len(critical_failures) != 1 else ''} failed",
            )
        )

    # 4. Primary metric against the tolerance (ADR 0001).
    if paired is not None:
        iv = paired.interval
        if iv.low < -gate.tolerance:
            reasons.append(
                Reason(
                    code="worse_than_tolerance",
                    severity="block",
                    message=f"The main score may have dropped by as much as {-iv.low:.3f} (95% range {iv.low:+.3f} to {iv.high:+.3f}); the most it may drop is {gate.tolerance:.3f}.",
                    summary=f"the main score may have dropped by up to {-iv.low:.2f} (allowed: {gate.tolerance:.2f})",
                )
            )
        # Sensitivity comes from the noise (A/A) spread, not this comparison's spread, which
        # is inflated by any real change.
        if noise is not None and noise.standard_error > 0:
            mde = MDE_FACTOR * noise.standard_error
            if mde > gate.tolerance:
                warnings.append(
                    f"This suite can only reliably detect drops larger than {mde:.3f}, more than the tolerance ({gate.tolerance:.3f}). Add cases or repeats to detect smaller regressions."
                )

    # 5. Cost and latency.
    cost_change = _pct_change(base_side.mean_cost_per_call_usd, cand_side.mean_cost_per_call_usd)
    if cost_change is None:
        warnings.append(
            "Cost was not compared: at least one side did not report cost for every call."
        )
    elif cost_change > gate.cost_regression.max_pct:
        sev = "block" if gate.cost_regression.action == "block" else "warn"
        msg = (
            f"Cost per call rose by {cost_change:.0f}% (limit {gate.cost_regression.max_pct:.0f}%)."
        )
        if sev == "block":
            reasons.append(
                Reason(
                    code="cost_regression",
                    severity="block",
                    message=msg,
                    summary=f"cost per call rose {cost_change:.0f}%",
                )
            )
        else:
            warnings.append(msg)
    latency_change = _pct_change(base_side.latency_p95_ms, cand_side.latency_p95_ms)
    if latency_change is not None and latency_change > gate.latency_p95_regression.max_pct:
        msg = f"95th-percentile latency rose by {latency_change:.0f}% (limit {gate.latency_p95_regression.max_pct:.0f}%)."
        if gate.latency_p95_regression.action == "block":
            reasons.append(
                Reason(
                    code="latency_regression",
                    severity="block",
                    message=msg,
                    summary=f"slow responses got {latency_change:.0f}% slower",
                )
            )
        else:
            warnings.append(msg)

    # 6. Noise floor (ADR 0012) and judge family.
    if noise is not None and noise.measurements < 3:
        warnings.append(
            f"The noise floor rests on {noise.measurements} A/A measurement(s); one run can miss rare variation. Run `mensura noise` until there are at least 3."
        )
    if noise is None:
        warnings.append(
            "The noise floor has not been measured for this suite and target. Run `mensura noise` and commit the record."
        )
    else:
        if not noise.exact_baseline:
            warnings.append(
                f"The noise floor ({noise.noise_id}) was measured on an earlier version of the baseline target."
            )
        if gate.tolerance < noise.recommended_tolerance:
            rate = false_block_rate(gate.tolerance, noise.standard_error, gate.confidence)
            warnings.append(
                f"The tolerance ({gate.tolerance:.3f}) is tighter than the measured noise allows "
                f"(recommended at least {noise.recommended_tolerance:.3f}). An unchanged version would be "
                f"blocked about {rate:.0%} of the time or more; raise the tolerance or add cases (ADR 0016)."
            )
    if judge.model is not None:
        target_families = {model_family(m) for m in base_side.models + cand_side.models}
        if model_family(judge.model) in target_families:
            warnings.append(
                f"The judge ({judge.model}) is from the same model family as the target; it may favour its own family's style."
            )

    verdict = verdict_of(reasons)
    report = ComparisonReport(
        comparison_id=_new_id(),
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        mensura_version=__version__,
        verdict=verdict,
        headline=headline(verdict, reasons, paired, gate),
        judge_line=judge_line(judge),
        reasons=reasons,
        warnings=warnings,
        suite_name=suite.name,
        suite_hash=suite.suite_hash,
        primary_metric=suite.config.primary_metric,
        tolerance=gate.tolerance,
        difference=paired.interval if paired else None,
        standard_error=paired.standard_error if paired else None,
        minimum_detectable_change=(
            MDE_FACTOR * noise.standard_error
            if noise is not None and noise.standard_error > 0
            else (paired.minimum_detectable_change if paired else None)
        ),
        bootstrap_method=paired.method if paired else None,
        noise_floor=noise,
        critical_failures=critical_failures,
        cost_change_pct=cost_change,
        latency_p95_change_pct=latency_change,
        judge=judge,
        baseline=base_side,
        candidate=cand_side,
        gate=gate,
        cases=rows,
    )
    return report


def headline(
    verdict: Verdict, reasons: list[Reason], paired: PairedResult | None, gate: GateConfig
) -> str:
    """One plain-English sentence a non-technical reader can act on."""
    if verdict == "ERROR":
        first = next(r for r in reasons if r.severity == "error")
        return f"ERROR: Mensura could not reach a trustworthy verdict. {first.message}"
    if verdict == "BLOCKED":
        blocks = [r for r in reasons if r.severity == "block"]
        parts = [r.summary or r.message for r in blocks]
        joined = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + ", and " + parts[-1]
        return f"BLOCKED: {joined[0].upper() + joined[1:]}."

    if paired is None:
        return "PASS"
    iv = paired.interval
    if iv.low > 0:
        return f"PASS: The candidate is better (main score {iv.low:+.3f} to {iv.high:+.3f})."
    return (
        f"PASS: No drop beyond the tolerance (main score changed by {iv.low:+.3f} to {iv.high:+.3f}; "
        f"the most it may drop is {gate.tolerance:.3f})."
    )


def judge_scores_present(records: list[RepeatRecord]) -> bool:
    return any(JUDGE in r.scores for r in records)
