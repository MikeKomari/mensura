"""Simulate A/A comparisons to check the gate's false-block rate and interval coverage.

Evidence for ADR 0015 (bootstrap method) and ADR 0016 (recommended tolerance).
Run:  uv run python scripts/simulate_aa.py [--trials 300]

Data model ("sparse", typical of LLM evals at temperature 0): 50 cases, 3 repeats per side;
80% of cases always right, 10% always wrong, 10% right with probability 0.6. Per-case score is
the mean over repeats; the A/A difference is two independent runs of the same version.
"""

from __future__ import annotations

import argparse
import warnings

import numpy as np

from mensura.stats import paired_bootstrap, recommended_tolerance

CASES, REPEATS = 50, 3


def sparse_aa(seed: int) -> np.ndarray:
    probs = np.random.default_rng(0).choice([1.0, 0.0, 0.6], size=CASES, p=[0.8, 0.1, 0.1])
    rng = np.random.default_rng(seed)
    a = (rng.random((CASES, REPEATS)) < probs[:, None]).mean(axis=1)
    b = (rng.random((CASES, REPEATS)) < probs[:, None]).mean(axis=1)
    return b - a


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--trials", type=int, default=300)
    parser.add_argument("--resamples", type=int, default=2000)
    args = parser.parse_args()
    warnings.simplefilter("ignore")
    print(f"{args.trials} trials per row, {args.resamples} bootstrap resamples, 95% intervals\n")
    print(
        "| Method | Coverage, smooth data (true diff 0.10) | Coverage of 0, sparse A/A | A/A block rate at tolerance 0.05 / 0.06 / 0.08 |"
    )
    print("|---|---|---|---|")
    for method in ("bca", "percentile", "basic"):
        smooth = 0
        lows, covered0, ses = [], 0, []
        for s in range(args.trials):
            d = np.random.default_rng(s).normal(0.10, 0.2, size=60)
            iv = paired_bootstrap(d, resamples=args.resamples, seed=s, method=method).interval  # type: ignore[arg-type]
            smooth += iv.low <= 0.10 <= iv.high
            res = paired_bootstrap(sparse_aa(s), resamples=args.resamples, seed=s, method=method)  # type: ignore[arg-type]
            lows.append(res.interval.low)
            covered0 += res.interval.low <= 0 <= res.interval.high
            ses.append(res.standard_error)
        low = np.array(lows)
        rates = " / ".join(f"{(low < -t).mean():.1%}" for t in (0.05, 0.06, 0.08))
        print(f"| {method} | {smooth / args.trials:.1%} | {covered0 / args.trials:.1%} | {rates} |")
        if method == "percentile":
            se = float(np.median(ses))
            percentile_lows, percentile_se = low, se
    print()
    for label, max_fb in (
        ("3.6 x SE (normal theory 5%)", 0.05),
        ("4.3 x SE (normal theory 1%)", 0.01),
    ):
        tol = recommended_tolerance(percentile_se, 0.95, max_fb)
        print(
            f"percentile, tolerance {label} = {tol:.3f}: observed A/A block rate {(percentile_lows < -tol).mean():.1%}"
        )
    print(f"(median A/A standard error {percentile_se:.4f})")


if __name__ == "__main__":
    main()
