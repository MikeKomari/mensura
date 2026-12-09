# 0016. Recommend a tolerance of about 4.3 × the A/A standard error

- **Status:** Accepted
- **Date:** 2026-12-07
- **Extends:** [0012](0012-noise-floor-and-tolerance.md)

## Context
The gate blocks when the low end of the 95% range is below `-tolerance`. For a version compared with itself, the measured change is centred on 0 with spread SE (the standard error), so in theory the chance of a false block is Φ(1.96 − tolerance / SE). That means a tolerance equal to the A/A interval width blocks unchanged versions much more than 2.5% of the time. Sparse LLM data is worse than the theory.

Evidence (`uv run python scripts/simulate_aa.py`, percentile bootstrap, 300 trials):

| Tolerance | Normal-theory false-block rate | Observed A/A block rate |
|---|---|---|
| 3.6 × SE = 0.062 | 5% | 11.7% |
| 4.3 × SE = 0.074 | 1% | 4.7% |

## Decision
`mensura noise` reports a **recommended tolerance of (1.96 + 2.33) × SE ≈ 4.3 × SE** of the A/A comparison, and `mensura compare` warns, with the estimated false-block rate, when `gate.yaml` sets a tighter tolerance. We chose **4.3 × SE (1% in theory, about 5% observed)** over **3.6 × SE (5% in theory, about 12% observed)** because the observed rate is what users experience.

## Alternatives considered
| Option | Why not |
|---|---|
| 3.6 × SE | Blocks unchanged versions about 1 time in 9 on sparse data. |
| Set tolerance automatically | The tolerance is a product decision (ADR 0012); Mensura only recommends a floor. |

## Consequences
- Good: a measured, explainable floor for the tolerance; A/A comparisons rarely block.
- Bad: on a 50-case suite the floor is several points of accuracy, so small regressions go undetected; the report says so (smallest detectable change).
- Accepted risk: accepting about a 5% A/A block rate at the recommended floor because the alternative is a gate that misses real regressions; teams can add cases or repeats to lower SE.
