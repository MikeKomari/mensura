# 0001. Compare baseline and candidate case by case, with bootstrap confidence intervals

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
LLM output changes from one run to the next even when nothing changed. A fixed rule such as "block if the score is below 0.85" or "block if the average dropped" cannot tell a real regression from that noise. Both versions are run on the same cases, so each case gives a direct before/after pair.

## Decision
We chose **a paired comparison with a bootstrap 95% confidence interval on the mean per-case difference** over **fixed score thresholds** because it measures the change against the measured noise, using the same cases on both sides.

A confidence interval is the range the true difference most likely lies in. The bootstrap builds it by re-drawing the cases many times with replacement and recomputing the difference each time. The exact method is in [0009](0009-bootstrap-unit-and-method.md).

## Alternatives considered
| Option | Why not |
|---|---|
| Fixed score threshold | Passes or blocks on noise; says nothing about whether the candidate changed. |
| Unpaired test (compare two averages) | Throws away the pairing, so it needs many more cases to detect the same change. |
| Paired t-test | Assumes normally distributed differences; scores are bounded and often lumpy (0/1). Bootstrap makes no such assumption. |

## Consequences
- Good: the gate reacts to real changes, not to noise; reports show per-case differences.
- Bad: needs repeats per case and a few seconds of computation; harder to explain than a threshold, so the README explains it in plain English.
- Accepted risk: accepting that a 95% interval is still wrong about 1 time in 20 because the tolerance (see [0012](0012-noise-floor-and-tolerance.md)) adds a margin on top.
