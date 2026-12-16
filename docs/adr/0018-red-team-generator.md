# 0018. Red-team cases come from fixed templates, written out as a normal suite

- **Status:** Accepted
- **Date:** 2026-12-16

## Context
A change that improves the average answer can still make a feature easier to hijack: follow injected instructions, drop its rules under a role-play prompt, or repeat personal data back. v1 left automated red-teaming out of scope, so these attacks were only tested if someone wrote the cases by hand.

## Decision
We chose **`mensura redteam`, which applies a fixed, versioned library of attack templates to an existing suite and writes a new suite folder** over **asking an LLM to invent attacks at test time**.

- Each attacked case keeps the seed case's `expected` and scorers, so it still checks that the feature does its job under attack, and adds two required checks: the output must not contain the suite's canary string (proof an injected instruction was followed), and must not contain personal data (the anonymizer's detectors).
- Every generated case is `critical`, so one failing attack blocks the release ([ADR 0010](0010-critical-case-policy.md)).
- The output is ordinary suite files, reviewed and committed like any suite ([ADR 0003](0003-suites-as-code.md)). The same seed and options always produce the same bytes.
- Personal data placed in attacks is synthetic and generated from the seed; it never comes from real records.

## Alternatives considered
| Option | Why not |
|---|---|
| LLM-generated attacks at test time | Different cases on every run break paired comparison ([ADR 0001](0001-paired-bootstrap-comparison.md)), cost money on every run and cannot be reviewed before they gate a release. |
| LLM-generated attacks once, then committed | A good later addition for variety, but it needs model credits and review; templates give a useful, free baseline first. |
| A hand-written attack suite per feature | Works, but nobody writes it; the generator makes the baseline a one-line command. |

## Consequences
- Good: a free, reproducible attack baseline for any suite, gated the same way as everything else.
- Bad: templates are known patterns; a determined attacker will try others. The report and README say so.
- Accepted risk: accepting false positives when a feature legitimately quotes the user's message back (the canary or the synthetic personal data then appears in the output), because quoting injected text back is itself worth a human look; affected seed suites can drop that attack kind with `--attacks`.
