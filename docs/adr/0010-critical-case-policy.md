# 0010. A critical case fails if any of its repeats fails

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
The brief says: block if any critical case fails, even when the average improves. With repeats, a case can pass on some repeats and fail on others.

## Decision
We chose **"all repeats must pass"** over **"most repeats must pass"** because a critical behaviour that works only sometimes is itself a defect. The policy is configurable in `gate.yaml` (`critical_policy: all | majority`).

## Alternatives considered
| Option | Why not |
|---|---|
| Majority of repeats | Lets a 1-in-3 failure of a critical behaviour ship. |
| Mean score above threshold | Same problem, less visible. |

## Consequences
- Good: flaky critical behaviour is caught.
- Bad: more repeats means more chances to block on a rare failure.
- Accepted risk: accepting occasional blocks on rare critical failures because the case is critical by definition; the report shows how many repeats failed.
