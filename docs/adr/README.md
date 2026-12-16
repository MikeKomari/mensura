# Architecture decision records

Each record explains one decision: the problem, what we chose, what we rejected and what it costs. Accepted records are binding; to change one, write a new record that supersedes it.

| # | Title | Status | Date |
|---|---|---|---|
| [0001](0001-paired-bootstrap-comparison.md) | Compare case by case, with bootstrap confidence intervals | Accepted | 2026-12-07 |
| [0002](0002-fail-closed.md) | Fail closed: an error is never a pass | Accepted | 2026-12-07 |
| [0003](0003-suites-as-code.md) | Suites are code, changed only through pull requests | Accepted | 2026-12-07 |
| [0004](0004-response-cache.md) | Cache target responses for reproducibility and cost | Accepted | 2026-12-07 |
| [0005](0005-calibrated-judge-before-blocking.md) | The LLM judge must be calibrated before it may block | Accepted | 2026-12-07 |
| [0006](0006-jsonl-results-sqlite-index.md) | Results in JSONL files; SQLite only as a rebuildable index | Accepted | 2026-12-07 |
| [0007](0007-ui-is-read-only-companion.md) | The web UI is a companion; the gate never depends on it | Accepted | 2026-12-07 |
| [0008](0008-serve-api-framework.md) | Use FastAPI for the `mensura serve` API | Accepted | 2026-12-07 |
| [0009](0009-bootstrap-unit-and-method.md) | Bootstrap over cases, using per-case means of the repeats | Superseded by 0015 (method) | 2026-12-07 |
| [0010](0010-critical-case-policy.md) | A critical case fails if any of its repeats fails | Accepted | 2026-12-07 |
| [0011](0011-errors-and-missing-results.md) | Any infrastructure error makes the verdict ERROR by default | Accepted | 2026-12-07 |
| [0012](0012-noise-floor-and-tolerance.md) | The tolerance must be larger than the measured noise floor | Accepted | 2026-12-07 |
| [0013](0013-no-trusted-metric-is-an-error.md) | No trusted metric left means ERROR, not PASS | Accepted | 2026-12-07 |
| [0014](0014-nous-portal-llm-provider.md) | Use the Nous Portal as the LLM provider | Accepted | 2026-12-07 |
| [0015](0015-percentile-bootstrap.md) | Use the percentile bootstrap, not BCa | Accepted | 2026-12-07 |
| [0016](0016-recommended-tolerance.md) | Recommend a tolerance of about 4.3 × the A/A standard error | Accepted | 2026-12-07 |
| [0017](0017-rag-metrics.md) | RAG metrics: a deterministic retrieval scorer and a faithfulness judge | Accepted | 2026-12-16 |
| [0018](0018-red-team-generator.md) | Red-team cases come from fixed templates, written out as a normal suite | Accepted | 2026-12-16 |
