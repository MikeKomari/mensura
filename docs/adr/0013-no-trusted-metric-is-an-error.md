# 0013. No trusted metric left means ERROR, not PASS

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
[ADR 0005](0005-calibrated-judge-before-blocking.md) removes an uncalibrated judge from blocking. If the primary metric is built only from judge scores, nothing is left to compare.

## Decision
We chose **ERROR (exit 2)** over **PASS with a warning** because passing without any trusted evidence is a silent pass, which [ADR 0002](0002-fail-closed.md) forbids. Critical-case checks that do not use the judge still run and are reported.

## Alternatives considered
| Option | Why not |
|---|---|
| PASS with a warning | Ships changes that were never measured by a trusted instrument. |
| Use the uncalibrated judge anyway | Contradicts ADR 0005. |

## Consequences
- Good: a judge-only suite cannot go green until someone has labelled and calibrated it.
- Bad: new judge-only suites are red until calibration is done.
- Accepted risk: accepting red CI on new judge-only suites because the fix (label 50 cases) is cheap and one-off.
