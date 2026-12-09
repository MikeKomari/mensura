# 0015. Use the percentile bootstrap, not BCa

- **Status:** Accepted
- **Date:** 2026-12-07
- **Supersedes:** the interval method in [0009](0009-bootstrap-unit-and-method.md). Resampling cases with per-case means is unchanged.

## Context
ADR 0009 chose the BCa interval. In LLM evals at temperature 0, most cases give the same answer on every run, so only a handful of per-case differences are non-zero. A simulation of that shape showed BCa's "95%" interval covering the true value only 85.7% of the time, which makes the gate block an unchanged version far too often.

Evidence (`uv run python scripts/simulate_aa.py`, 300 trials, 2,000 resamples):

| Method | Coverage, smooth data | Coverage of 0, sparse A/A | A/A block rate at tolerance 0.05 / 0.06 / 0.08 |
|---|---|---|---|
| BCa | 94.7% | 85.7% | 34.3% / 23.7% / 10.0% |
| Percentile | 94.7% | 95.3% | 25.0% / 12.0% / 3.0% |
| Basic | 93.7% | 99.7% | 18.0% / 6.0% / 1.3% |

## Decision
We chose **the percentile bootstrap** over **BCa** and **basic** because it keeps its promised 95% coverage on both smooth and sparse data. `gate.yaml` can still select `bca` or `basic` (`bootstrap_method`), and the report names the method used.

## Alternatives considered
| Option | Why not |
|---|---|
| BCa (ADR 0009) | Under-covers on sparse data (85.7%), so it blocks unchanged versions too often. |
| Basic | Over-covers on sparse data (99.7%), which costs power to detect real regressions. |

## Consequences
- Good: the interval means what it says on the data Mensura actually sees.
- Bad: percentile is slightly less accurate than BCa for strongly skewed, dense data.
- Accepted risk: accepting a small loss of accuracy on skewed dense data because over-blocking on sparse data is the more common and more costly failure.
