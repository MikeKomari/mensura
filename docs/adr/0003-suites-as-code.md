# 0003. Suites are code, changed only through pull requests

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
If the test cases can change silently, a "pass" can be bought by deleting the hard cases. Comparisons are only fair when both sides ran on exactly the same cases.

## Decision
We chose **suites as versioned files in the repository** (`suite.yaml` + `cases.jsonl`), reviewed in pull requests, over **suites stored in a database or edited in the UI**. Every run records a hash of the suite files, and a comparison refuses to run when baseline and candidate used different suite hashes.

## Alternatives considered
| Option | Why not |
|---|---|
| Suites in a database, edited in the UI | No review trail; easy to change silently. |
| Suites generated on the fly | Not reproducible. |

## Consequences
- Good: every case change is reviewed and visible in git history; comparisons are always like for like.
- Bad: adding cases needs a pull request, even for small fixes.
- Accepted risk: accepting that baseline runs must be re-done after a suite change because comparing different case sets would be meaningless.
