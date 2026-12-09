# 0002. Fail closed: an error is never a pass

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
A release gate that passes when it crashes, times out or cannot read its inputs is worse than no gate: it gives false confidence. CI systems treat exit code 0 as success.

## Decision
We chose **fail closed** over **fail open** because a missed regression costs more than a re-run. Exit codes are fixed: `0` pass, `1` blocked, `2` error. Any condition where Mensura cannot reach a trustworthy verdict exits `2`. How errors inside a run are counted is in [0011](0011-errors-and-missing-results.md).

## Alternatives considered
| Option | Why not |
|---|---|
| Fail open (pass on error) | A provider outage would silently ship whatever changed. |
| Treat errors as blocked (exit 1) | Hides the difference between "worse" and "could not tell"; the fix is different. |

## Consequences
- Good: CI can never go green on a broken run.
- Bad: provider outages turn CI red; someone has to re-run.
- Accepted risk: accepting occasional red builds caused by provider outages because a re-run is cheap (cache, [0004](0004-response-cache.md)) and a silent pass is not.
