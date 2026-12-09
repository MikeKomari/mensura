# 0004. Cache target responses for reproducibility and cost

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
A suite of about 50 cases with 3 repeats is 150 calls per side, plus judge calls. Re-running an unchanged baseline on every pull request wastes money and adds new noise.

## Decision
We chose **a response cache keyed by a hash of target version, target fingerprint, input, parameters and repeat number** over **always calling the target**. Re-running an unchanged target costs nothing and returns the same results. `--no-cache` forces fresh calls. The noise run always bypasses the cache for its second side (see [0012](0012-noise-floor-and-tolerance.md)), otherwise it would measure zero noise.

## Alternatives considered
| Option | Why not |
|---|---|
| No cache | Costs money on every PR; baseline drifts between PRs. |
| Store only aggregated scores | Cannot re-score with a new scorer or rubric without calling the target again. |

## Consequences
- Good: cheap re-runs; a crashed run resumes from the cache; baseline is stable across PRs.
- Bad: a cached baseline can hide drift in the provider's model behind the same name.
- Accepted risk: accepting a stale cache when a target changes without changing its version label or fingerprint because Mensura cannot see inside HTTP or shell targets. Mitigation: the fingerprint includes every config file the target declares, and `--no-cache` is one flag away.
