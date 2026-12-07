# 0011. Any infrastructure error makes the verdict ERROR by default

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
A run can lose results: timeouts after all retries, provider rate limits, a crashed shell command, the budget cap. Dropping those cases would bias the comparison (hard cases often time out).

## Decision
We separate **errors** (no usable response: network, timeout after retries, HTTP 5xx/429, non-zero exit, budget abort) from **failures** (a response that scored badly, including invalid JSON). Failures are scored. Errors are counted, and if the error rate on either side exceeds `max_error_rate` (default `0`) the verdict is ERROR, exit `2`. We chose this over **dropping errored cases** because missing data is not evidence of a pass.

## Alternatives considered
| Option | Why not |
|---|---|
| Drop errored cases and compare the rest | Biased; can hide a regression that shows up as timeouts. |
| Score errors as 0 | Turns provider outages into "regressions" and blocks. |

## Consequences
- Good: no verdict rests on partial data unless the team chose a tolerance.
- Bad: one stubborn timeout turns CI red.
- Accepted risk: accepting red builds from transient errors because the cache makes a re-run nearly free.
