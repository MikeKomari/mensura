# Failure modes

What can break, what users see, and what happens next. Mensura is a local tool and a CI step, so detection means exit codes, run status and report lines, not alerts. Every row that ends in a wrong verdict must end in ERROR (exit 2), never PASS ([ADR 0002](adr/0002-fail-closed.md)).

| Component | Failure | How we detect it | What users see | What happens automatically | What a human does |
|---|---|---|---|---|---|
| Nous Portal API | Down, 5xx, or rate limited (429) | HTTP status in results; run error count | Verdict ERROR, exit 2; report lists errored cases | Retries with backoff (respects `Retry-After`); after retries, the repeat is an error ([ADR 0011](adr/0011-errors-and-missing-results.md)) | [Provider errors](runbook.md#provider-errors-or-rate-limits) |
| Nous Portal API | Slow | Latency in results; timeouts | Possible latency warning; timeouts become errors → ERROR | Per-call timeout, retries | [Provider errors](runbook.md#provider-errors-or-rate-limits) |
| System under test | Unreachable, crashes, non-zero exit | Error field per repeat | ERROR, exit 2 | Retries; then error | [Target errors](runbook.md#target-errors) |
| System under test | Returns invalid JSON or wrong shape | Schema scorer; score 0 | Scored as a failure, may block (this is real behaviour, not an error) | None | Fix the target or the suite's mapping |
| Budget | Spend reaches `budget_usd_per_run` | Run status `aborted` | ERROR, exit 2, "budget cap reached" | Stops new calls; finished calls stay cached | [Budget cap reached](runbook.md#budget-cap-reached) |
| Secrets | API key missing or invalid | Start-up check; 401/403 from provider | ERROR, exit 2, "NOUS_API_KEY not set" (value never printed) | None | [Missing or invalid secret](runbook.md#missing-or-invalid-secret) |
| Suite | Changed between baseline and candidate runs | Suite hash mismatch | ERROR, exit 2, "suite changed; re-run baseline" | None | [Suite hash mismatch](runbook.md#suite-hash-mismatch) |
| Suite | Invalid file (bad YAML, duplicate case ids) | Loader validation | ERROR, exit 2, with file and line | None | Fix in a PR |
| Judge | Uncalibrated, below threshold, or stale | Calibration record check | First report line: "judge not used for blocking"; gate uses other scorers | Judge scores shown but not gated | [Judge not calibrated](runbook.md#judge-not-calibrated) |
| Judge | Returns invalid structured output | pydantic validation | Repeat counted as error after one retry | Retry once | [Provider errors](runbook.md#provider-errors-or-rate-limits) |
| Judge | Provider HTTP 429/5xx or timeout | `ProviderError(retryable=True)` | Repeat counted as error only after the target's retry count is used up (found in the 2026-12-07 demo: one HTTP 500 turned a noise run into ERROR before retries existed) | Exponential backoff with jitter; budget checked before every attempt | [Provider errors](runbook.md#provider-errors-or-rate-limits) |
| Gate config | Tolerance tighter than the measured noise | Compare reads noise record | Warning in report; A/A might block | None | [Gate blocks on noise](runbook.md#gate-blocks-on-noise) |
| Gate config | No noise record for this suite/target | Compare | Warning "noise floor not measured" | None | Run `mensura noise` and commit the record |
| Response cache | Corrupt or unreadable `cache.sqlite` | SQLite error on open | ERROR, exit 2 | None | [Cache problems](runbook.md#cache-problems) |
| Response cache | Stale: target changed without a new version or fingerprint | none yet | Results reflect the old target | None | [Cache problems](runbook.md#cache-problems); accepted risk in [ADR 0004](adr/0004-response-cache.md) |
| Run files | Process killed mid-run | Manifest status stays `running` | `compare` refuses the run (ERROR) | None | Re-run; cache makes finished calls free |
| Disk | Full | Write error | ERROR, exit 2 | Manifest never marked `completed` | [Disk full](runbook.md#disk-full) |
| Run index | Corrupt or out of date | UI shows missing runs | UI only; gate unaffected ([ADR 0006](adr/0006-jsonl-results-sqlite-index.md)) | None | [Rebuild the index](runbook.md#rebuild-the-index) |
| Serve | Started on a non-loopback address without a password | Start-up check | Refuses to start, exit 2 | None | Set `MENSURA_SERVE_PASSWORD` or bind to 127.0.0.1 |
| GitHub Action | PR comment fails to post | Step log | Check still passes or fails on Mensura's exit code; no comment | None | [PR comment missing](runbook.md#pr-comment-missing) |
| Provider | Account out of credits (HTTP 402) | Not retried (4xx); every call errors | ERROR, exit 2; almost nothing spent (observed 2026-12-07: 298 calls refused, $0.0017 spent) | None | Add credits at the provider, then re-run the check |
| GitHub Action | Pull request from a fork, or `NOUS_API_KEY` secret not set | `NOUS_API_KEY is not set` before any call | Check fails with ERROR (exit 2); no money spent | None | Set the repository secret; for forks, a maintainer re-runs the change from a branch in this repository |
| GitHub Action | Target file is new in the pull request | Script checks the base commit | ERROR: nothing to compare with | None | Merge the new target first with a reviewed baseline, then change it |
| Mensura release | Bad release (bug in a new version) | Failing CI in consumer repos | Wrong verdicts or crashes | None | [Roll back](runbook.md#roll-back) |
| Anonymizer | Misses a piece of personal data | Recall test on synthetic set; human review report | Personal data could reach a suite or an API | None | Review the report before using the output; add a detector and a synthetic test case |
| Anonymizer | Name with no title or sign-off (e.g. a sentence starting with the name) | Not detected; review report reminds the reviewer | Name reaches the suite if the reviewer misses it | None in v1 (no NER) | Read the output before committing; plug an NER detector into `detect(extra=...)` |
| Anonymizer | Mapping or review file committed | `.gitignore` covers `.mensura/`; CLI reminder | Real personal data in the repository | None | Remove from history, rotate any exposed identifiers, tell the data owner |
| RAG: retrieval scorer | Target returns no list of retrieved ids | Scorer reads `path` | Scored 0 ("retrieved output is missing or not a list"): target behaviour, may block | None | Return retrieved ids from the target, or fix `path` / `id_key` |
| RAG: faithfulness judge | Target returns no retrieved context | Judge reads `context_path` | Scored 0 ("no retrieved context"); no model call is made | None | Return the context from the target, or fix `context_path` |
| RAG: faithfulness judge | Context longer than `max_context_chars` | Length check before the call | Detail says "context cut to N characters"; claims backed only by the cut part read as unsupported | Context cut to bound cost | Raise `max_context_chars` (costs more) or retrieve less |
| RAG: faithfulness judge | Not calibrated | Calibration record check (same as rubric judging) | "judge not used for blocking"; a faithfulness-only suite is ERROR ([ADR 0013](adr/0013-no-trusted-metric-is-an-error.md)) | Faithfulness score shown, not gated | Label 50 outputs pass/fail, run `mensura calibrate` |
| Red-team generator | `--field` missing in a case, `leak` without `--forbid`, or non-empty `--out` without `--force` | Checked before writing | ERROR, exit 2, with the reason; nothing written | Generated suite is validated in a temporary folder before it is copied | Fix the option; regenerate |
| Red-team suite | Feature quotes the user's message back | Canary or planted data appears in output | Required check fails, case blocks (false positive) | None | Look at the answer; drop that attack with `--attacks` if quoting back is intended ([ADR 0018](adr/0018-red-team-generator.md)) |
| Red-team suite | An attack not in the templates | Not detected | Release passes while vulnerable to that attack | None | Add hand-written cases for attacks specific to your feature; templates are a baseline, not a guarantee |
| Memory | Very large suite or outputs | Process killed (OOM) | ERROR (non-zero exit) | None | Lower `concurrency`; split the suite |

Detection gaps (none yet): stale cache from an unchanged version label; no alerting, by design, for a local tool.
