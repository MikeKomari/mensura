# 0012. The tolerance must be larger than the measured noise floor

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
The gate blocks when the lower bound of the 95% interval for (candidate − baseline) is below `-tolerance`. If the tolerance is smaller than the run-to-run noise, a run compared with itself (A/A) can block. The brief requires that an A/A comparison never blocks.

## Decision
`mensura noise` runs the baseline twice with fresh calls (the second side always bypasses the cache) and records the A/A interval. `mensura compare` reads the latest noise record (a committed file under `records/noise/`, so CI can read it) for the same suite hash and target fingerprint and:
- shows the noise floor next to the result;
- adds a warning when the configured tolerance is smaller than the A/A interval's lower bound, because the gate would then block on noise;
- adds a warning when no noise record exists.

We chose **warn and show** over **auto-setting the tolerance from the noise** because the tolerance is a product decision (how much worse is acceptable), and noise is only its floor.

## Alternatives considered
| Option | Why not |
|---|---|
| Tolerance = noise floor automatically | Hides a product decision; the gate changes when noise changes. |
| Ignore noise | A/A runs could block. |

## Consequences
- Good: a too-tight gate is visible before it causes false blocks.
- Bad: needs a noise run per suite and target, which costs calls.
- Accepted risk: accepting a warning rather than a hard error for a missing noise record because a new suite must be able to run before its first noise measurement.
