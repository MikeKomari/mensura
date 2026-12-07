# 0005. The LLM judge must be calibrated against human labels before it may block a release

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
An LLM judge is a model scoring another model. It can be biased (towards longer answers, towards the first answer it sees, towards its own model family) or simply wrong. A gate that blocks on an unchecked judge blocks on noise.

## Decision
We chose **calibration first** over **trusting the judge by default**. `mensura calibrate` compares judge verdicts with human labels on at least 50 cases and reports agreement rate, Cohen's kappa (agreement corrected for chance) and a confusion table. If agreement is below 80% or kappa below 0.6 (both configurable), judge scores are not used for blocking, and the report says so in its first line. The calibration record is a committed file under `records/calibration/`, so CI can read it. A calibration is tied to the judge model, rubric version and suite hash; changing any of them makes it stale, and a stale calibration counts as uncalibrated.

## Alternatives considered
| Option | Why not |
|---|---|
| Trust the judge by default | Blocks or passes on an unmeasured instrument. |
| Never use a judge | Loses the only scalable signal for free-text quality. |

## Consequences
- Good: every judge-based block is backed by measured agreement with people.
- Bad: someone has to label at least 50 cases per suite and rubric.
- Accepted risk: accepting that human labels have their own noise because two-person labelling is out of scope for v1; the kappa threshold leaves margin.
