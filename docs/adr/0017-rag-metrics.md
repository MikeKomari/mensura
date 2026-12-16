# 0017. RAG metrics: a deterministic retrieval scorer and a faithfulness judge

- **Status:** Accepted
- **Date:** 2026-12-16

## Context
Teams that ship retrieval-augmented features (search, then answer from what was found) need two questions answered on every change: did retrieval still find the right documents, and does the answer stay within what was found? v1 left RAG metrics out of scope. A string match on the answer cannot tell a grounded answer from a confident invention.

## Decision
We chose **two pieces that reuse what Mensura already trusts** over **a separate RAG evaluation module**:

1. A `retrieval` scorer with no model call. The target returns the ids of the documents it retrieved; the case lists the ids it must retrieve. The scorer reports recall, precision, reciprocal rank or hit, as configured.
2. A `faithfulness` judge kind (`judge.kind: faithfulness`). The judge lists the claims in the answer and marks each one supported or not by the retrieved context the target returned. Score = supported claims / all claims; an answer with no factual claims (for example "I don't know") scores 1.

Faithfulness is an LLM judge, so [ADR 0005](0005-calibrated-judge-before-blocking.md) applies unchanged: it carries no weight in the gate until it is calibrated against at least 50 human labels, and [ADR 0013](0013-no-trusted-metric-is-an-error.md) still turns a judge-only suite into ERROR until then. Its prompt is versioned separately, so its cache entries and calibration records never mix with rubric judging.

## Alternatives considered
| Option | Why not |
|---|---|
| A separate RAG module with its own judge, cache and calibration | Duplicates the judge, cache and calibration paths, and would let an uncalibrated RAG judge block, against ADR 0005. |
| LLM-graded context recall (the judge decides if the context covers the reference) | Costs a model call per repeat for a question that document ids answer exactly and for free. Kept as a later option for targets that cannot return ids. |
| Claim extraction and claim checking as two model calls | Twice the cost and twice the failure points for little gain at temperature 0; one structured call returns both. |

## Consequences
- Good: retrieval regressions are caught with no model cost; faithfulness gets the same bias controls, cache, budget and calibration as rubric judging.
- Bad: a suite has one LLM judge, so it can use rubric judging or faithfulness, not both.
- Accepted risk: accepting one judge per suite because splitting a suite in two (one per judge kind) is a cheap workaround and keeps calibration one-to-one with a judge.
- Accepted risk: accepting that the retrieved context is truncated to `max_context_chars` (default 12 000) before judging, because it bounds cost per call; the score detail says when it happened.
