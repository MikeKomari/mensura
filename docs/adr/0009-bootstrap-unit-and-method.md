# 0009. Bootstrap over cases, using per-case means of the repeats

- **Status:** Superseded by [0015](0015-percentile-bootstrap.md) (interval method only; the resampling unit stands)
- **Date:** 2026-12-07

## Context
Each case runs N times per side (default 3). Repeats of the same case are not independent samples of the suite; treating 50 cases × 3 repeats as 150 independent points would make the interval look narrower than it is.

## Decision
We chose **one difference per case** (candidate mean over repeats minus baseline mean over repeats) **and resampling cases**, over **resampling individual repeats**. The interval is the bias-corrected and accelerated (BCa) bootstrap from `scipy.stats.bootstrap`, 10,000 resamples, with a fixed seed recorded in the report so the same inputs always give the same interval.

## Alternatives considered
| Option | Why not |
|---|---|
| Resample repeats as independent points | Overstates confidence. |
| Two-level (hierarchical) bootstrap | More correct in theory; adds complexity the per-case mean already mostly covers. Revisit if A/A runs show the interval is too narrow. |
| Percentile bootstrap | Simpler, but less accurate for skewed differences; BCa costs nothing extra here. |

## Consequences
- Good: honest interval width; reproducible numbers.
- Bad: with few cases the interval is wide and the gate cannot detect small changes.
- Accepted risk: accepting low power on small suites because blocking on noise is worse; the report states the smallest change the suite can detect.
