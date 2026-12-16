# Mensura PRD

Mensura answers one question for any feature built on a large language model (LLM): **is the new version actually better, or did we just change it?** It runs the same test cases against the current version (baseline) and the proposed one (candidate), scores both, compares them with statistics that account for random variation, and blocks the release when the candidate is worse by more than that variation.

## Problem
LLM output varies between runs even when nothing changed. Teams change a prompt or a model, eyeball a few outputs, and ship. Some changes that look better are just noise, and some real regressions slip through because nobody compared case by case. Off-the-shelf eval tools report averages, but they don't measure noise or check the judge model, so their pass/fail can't be trusted as a release gate.

## Users
| User | Need |
|---|---|
| AI engineer | Know before merging whether a prompt, model or pipeline change made things worse; reproduce the result locally. |
| Reviewer / product owner | Read the PR comment and understand the verdict and why, without statistics training. |
| Labeller (often the reviewer) | Mark outputs pass/fail quickly so the LLM judge can be checked against people. |
| First integration: Scriba | Plug in its document-extraction agent as a target without changes to Mensura. |

## Goals and success metrics
| Goal | Metric | Target |
|---|---|---|
| Never block on noise | Share of A/A comparisons (baseline vs. itself) that block | 0 of the A/A comparisons run for the demo suite. Count: `TBD` |
| Catch real regressions | Planted `regression-demo` candidate is blocked | Blocked, exit 1 |
| Critical cases are absolute | Failing critical case with a better average | Blocked, exit 1 |
| Fail closed | Error paths that exit 0 | 0 (tested) |
| Trustworthy judge | Judge vs. human agreement / Cohen's kappa on the demo suite | ≥ 80% / ≥ 0.6 to gate; measured: `TBD` |
| Readable verdict | Time for a first-time reader to find why a comparison was blocked in the UI | ≤ 60 seconds. OPEN QUESTION: who runs this hallway test, and with how many people? |
| Cheap re-runs | Cost of re-running an unchanged baseline | 0 calls (cache) |
| Affordable CI | Cost per demo PR run | `TBD` (measure with the run's cost report) |

## Scope
**In (v1):** CLI (`run`, `compare`, `noise`, `calibrate`, `anonymize`, `serve`); suites as files; three target kinds (HTTP, Python callable, shell command); non-judge scorers; LLM judge with rubric, bias controls and calibration; response cache; cost tracking and budget cap; gate with exit codes; Markdown, HTML and JSON reports; anonymizer for Indonesian personal data; web UI (runs, comparison, suite browser, labelling, noise); reusable GitHub composite action; demo suite and a `regression-demo` candidate.

**Out (v1):** running or editing suites from the UI; multi-user accounts; a hosted service; production traffic monitoring; target kinds beyond the three listed.

**In (v1.1, added 2026-12-16):** RAG metrics (retrieval scorer, faithfulness judge; [ADR 0017](adr/0017-rag-metrics.md)) and a template-based red-team generator ([ADR 0018](adr/0018-red-team-generator.md)). Still out: LLM-generated attacks, LLM-graded context recall, more than one judge per suite.

## Requirements
| ID | Requirement | Priority |
|---|---|---|
| R-01 | Suites are folders with `suite.yaml` and `cases.jsonl`; each case has `id`, `input`, `expected`, `tags`, `critical`. | Must |
| R-02 | Targets: HTTP endpoint (method, URL, request and response mapping), Python callable (`module:function`), shell command (JSON on stdin, JSON on stdout), each with a version label. | Must |
| R-03 | Scorers: exact, normalized (whitespace, case, Unicode), JSON field match with per-field weights and normalizers (numbers, dates, Indonesian currency like `Rp 1.234.567,00`), numeric tolerance, regex/contains/must-not-contain, schema validity, latency and cost thresholds, LLM judge. | Must |
| R-04 | Runs use a concurrency limit, timeouts, retries and N repeats per case (default 3). | Must |
| R-05 | Response cache keyed by target version, fingerprint, input, parameters and repeat; `--no-cache` flag. | Must |
| R-06 | Tokens and estimated cost per run; per-run budget cap aborts the run. | Must |
| R-07 | Paired comparison with per-case differences and a bootstrap 95% confidence interval on the primary metric. | Must |
| R-08 | `mensura noise` runs an A/A comparison and records the noise floor. | Must |
| R-09 | Gate: block on any failing critical case; block when the interval's lower bound is below `-tolerance`; warn or block on cost or p95 latency regressions above a set percentage. | Must |
| R-10 | Exit codes `0` pass, `1` blocked, `2` error; errors never pass. | Must |
| R-11 | LLM judge: written rubric with anchored examples, structured score + reason, temperature 0, randomised and swapped order in pairwise mode with inconsistencies counted as ties, model families recorded, length-neutral rubric. | Must |
| R-12 | `mensura calibrate` reports agreement, Cohen's kappa and a confusion table from ≥ 50 human labels (UI or CSV); below thresholds the judge cannot block and the report says so first. | Must |
| R-13 | `mensura anonymize` detects emails, Indonesian phone numbers, NIK, NPWP, bank account numbers and (optionally) names; consistent placeholders; review report; recall measured on a synthetic set. | Must |
| R-14 | Reports: Markdown (verdict first), HTML (per-case table, filters), JSON (everything). | Must |
| R-15 | `mensura serve`: static UI + API on 127.0.0.1; password from env var when exposed. | Must |
| R-16 | UI pages: runs, comparison, suite browser (read-only), labelling with keyboard shortcuts, noise over time. | Must |
| R-17 | Reusable composite GitHub Action: install, compare, post PR comment, fail the check when blocked; path filters; secrets never logged. | Must |
| R-18 | Report states the smallest change the suite can detect. | Should |
| R-19 | PR comment links to the UI comparison page when a report URL is configured. | Should |
| R-20 | Judge from a different model family than the target (demo: Google target, OpenAI judge via Nous Portal). | Should |
| R-21 | `retrieval` scorer: recall, precision, reciprocal rank or hit of retrieved document ids against the ids a case must retrieve; no model call. (v1.1) | Must |
| R-22 | `faithfulness` judge kind: share of the answer's claims supported by the retrieved context the target returned; same cache, budget and calibration rules as the rubric judge. (v1.1) | Must |
| R-23 | `mensura redteam`: writes a new suite from an existing one with prompt-injection, jailbreak, personal-data and (optional) prompt-leak attacks; every case critical; same inputs give the same files. (v1.1) | Must |
| R-24 | `no_pii` scorer: fails when the output contains personal data found by the anonymizer's detectors. (v1.1) | Must |

## Acceptance criteria
1. `mensura run`, `compare`, `noise`, `calibrate` and `anonymize` work on the demo suite.
2. An A/A comparison passes; the planted regression is blocked, with a report a non-technical reader can follow.
3. A judge calibration report exists with real agreement numbers.
4. The GitHub Action posts a PR comment and fails the check when blocked.
5. `mensura serve` shows the blocked comparison; a first-time user finds why it was blocked within a minute.
6. Human labels entered in the UI feed `mensura calibrate`.
7. All tests and linters pass in CI, including the test list in the [TSD](TSD.md#test-plan).

## Release plan
| Phase | Delivers | Gate |
|---|---|---|
| 0 | Design docs, skeleton | Your approval |
| 1 | Suite and target formats, non-judge scorers, demo-suite proposal | Your approval |
| 2 | Runner, cache, cost cap, noise, comparison, gate, reports | none |
| 3 | LLM judge and calibration | Your approval + human labels |
| 4 | Anonymizer | none |
| 5 | Web UI + Playwright end-to-end test | Your approval |
| 6 | GitHub Action, two demo PRs, docs refresh, final report | Your approval |

## Open questions
1. Who runs the "find why it was blocked within a minute" test, and with how many people?
