# Mensura TSD

Mensura is one Python package with a command-line tool, a GitHub Action that wraps it, and a small web UI it serves. It runs a suite of test cases against two versions of an LLM feature, scores every output, compares the two versions case by case, and returns a verdict as an exit code: `0` pass, `1` blocked, `2` error. Everything it decides comes from files in the repository and the results of the runs, so CI and a laptop reach the same verdict.

## Scope and non-goals
In scope: everything in the [PRD](PRD.md#scope). Non-goals: running or editing suites from the UI, user accounts, hosting, production monitoring, RAG metrics, red-teaming, target kinds beyond HTTP, Python callable and shell command.

## Architecture
- **L0 context** ([L0-context.puml](architecture/L0-context.puml)): engineers use the CLI, reviewers use the browser, GitHub runs the action. Mensura calls the system under test and the Nous Portal API, and posts comments back to GitHub.
- **L1 containers** ([L1-containers.puml](architecture/L1-containers.puml)): the CLI does all the work. The serve API and static UI only read results and write human labels. Repository files (suites, config, labels, records) are reviewed in pull requests. Local state (run results, reports, cache, index) lives in `.mensura/` and is never committed.

## Components
All paths are planned module locations under `src/mensura/`; today only `cli.py` and `exit_codes.py` exist.

| Component | Responsibility | Tech | Path |
|---|---|---|---|
| CLI | Commands, argument parsing, exit codes | typer | `cli.py`, `exit_codes.py` |
| Suite loader | Read and validate `suite.yaml` + `cases.jsonl`; compute suite hash | pydantic, PyYAML | `suite.py` |
| Targets | Call the system under test: HTTP, Python callable, shell | httpx (async), asyncio | `targets/` |
| Providers | LLM provider interface; Nous Portal implementation (OpenAI-compatible chat completions, [ADR 0014](adr/0014-nous-portal-llm-provider.md)) | httpx | `providers/` |
| Scorers | Score one output against `expected` | stdlib, jsonschema-like checks | `scorers/` |
| Normalizers | Numbers, dates, Indonesian currency, whitespace, case, Unicode | stdlib | `scorers/normalize.py` |
| Runner | Concurrency, timeouts, retries, repeats, cost cap | asyncio | `runner.py` |
| Cache | Get/put responses by key | SQLite (WAL) | `cache.py` |
| Cost | Token counts × price table | pydantic | `cost.py` |
| Comparison | Per-case differences, bootstrap interval, detectable change | numpy, scipy | `compare.py` |
| Gate | Apply `gate.yaml`, produce verdict and reasons | pydantic | `gate.py` |
| Judge | Rubric prompts, pointwise and pairwise modes, bias controls | provider interface | `judge/` |
| Calibration | Agreement, Cohen's kappa, confusion table | numpy | `calibrate.py` |
| Anonymizer | Detect and replace personal data; review report | regex, optional NER | `anonymize/` |
| Red-team generator | Write an attack suite from an existing suite (v1.1) | templates, no model | `redteam.py` |
| Reports | Markdown, HTML, JSON | Jinja2 | `reports/` |
| Run index | Rebuildable SQLite index for the UI | SQLite | `index.py` |
| Serve API | Read API + label writes ([contract](api/openapi.yaml)) | FastAPI, uvicorn ([ADR 0008](adr/0008-serve-api-framework.md)) | `serve/` |
| Web UI | Five pages, built to static files and shipped inside the package | Next.js, TypeScript, Lucide icons | `ui/` → `src/mensura/serve/static/` (`npm run export`) |
| GitHub Action | Install, compare, comment, fail the check | composite action | `action.yml` |

## File formats

### Suite (`suites/<name>/`)
```yaml
# suite.yaml
name: invoice-fields
version: 1
description: Extract invoice number, date and total.
primary_metric: score          # weighted mean of the scorers below
pass_threshold: 0.8            # a repeat passes when its score >= this
scorers:
  - type: json_fields
    weight: 1.0
    fields:
      invoice_number: { weight: 1, normalize: [strip, casefold] }
      date:           { weight: 1, normalize: [date] }
      total:          { weight: 2, normalize: [currency_id], tolerance: 0.01 }
  - type: schema
    required: true             # a failing required check makes the repeat fail regardless of score
    schema: { type: object, required: [invoice_number, date, total] }
  - type: latency
    max_ms: 8000
    weight: 0                  # reported, not scored
```
```jsonl
{"id": "inv-001", "input": {"text": "..."}, "expected": {"invoice_number": "INV-9", "date": "2024-03-01", "total": 1234567.0}, "tags": ["date-id"], "critical": false}
```
The suite hash is SHA-256 over `suite.yaml` and `cases.jsonl` bytes. Case ids must be unique; the loader rejects duplicates.

### Target (`targets/<name>.yaml`)
```yaml
name: demo-extractor
version: prompt-v3            # label you control; part of the cache key
fingerprint_files: [examples/demo/prompt_v3.txt]   # hashed into the cache key
kind: python                  # http | python | shell
python: { callable: "examples.demo.target:extract", params: { model: "deepseek/deepseek-v4.1-flash" } }
# kind: http
# http: { method: POST, url: "http://127.0.0.1:8000/extract",
#         request: { body: { document: "$.input.text" } },
#         response: { output: "$.result", input_tokens: "$.usage.in", output_tokens: "$.usage.out", model: "$.model" },
#         headers_from_env: { Authorization: SCRIBA_TOKEN } }
# kind: shell
# shell: { argv: ["python", "scripts/scriba_cli.py", "--json"] }
timeout_s: 60
retries: 3
concurrency: 4
```

### Target contract (how Scriba plugs in)
Every target kind maps to the same contract. Mensura sends:
```json
{"input": <case input>, "params": {<target params>}, "case_id": "inv-001", "repeat": 0}
```
and expects:
```json
{"output": <any JSON>, "usage": {"input_tokens": 0, "output_tokens": 0, "model": "name"}}
```
`usage` is optional; without it cost shows as "not reported" and the cost check is skipped **with a visible note**, never silently passed. Python callables take one `dict` and return one `dict` (sync or async). Shell commands read the request on stdin and write the response on stdout; a non-zero exit is an error. Shell commands run without a shell (`argv` list), so case data cannot inject commands.

### Gate (`gate.yaml`)
```yaml
confidence: 0.95
bootstrap_resamples: 10000
bootstrap_method: percentile  # ADR 0015
seed: 1234
tolerance: OPEN QUESTION      # set from the measured noise floor (ADR 0012)
critical_policy: all          # all | majority (ADR 0010)
max_error_rate: 0.0           # ADR 0011
cost_regression:    { max_pct: 20, action: warn }   # warn | block
latency_p95_regression: { max_pct: 25, action: warn }
judge: { min_agreement: 0.80, min_kappa: 0.60, min_labels: 50 }
budget_usd_per_run: OPEN QUESTION
```

### Run results (`.mensura/runs/<run_id>/`)
- `manifest.json`: run id, status (`running` → `completed` | `aborted` | `error`), Mensura version, git SHA, suite name and hash, target name, version and fingerprint, repeats, models used, seeds, totals. Written with write-to-temp-then-rename so it is never half-written.
- `results.jsonl`: one line per case × repeat: output, error, per-scorer scores, overall score, pass, judge reason, latency, tokens, cost, cache hit. Appended as each call finishes.
- A comparison only accepts runs with status `completed`.

### Records (`records/`, committed)
`records/noise/<suite>/<id>.json` and `records/calibration/<suite>/<id>.json`. They live in the repository so CI can read them; local state is empty in CI.

### Labels (`labels/<suite>/<rubric>.jsonl`, committed)
One line per label, keyed by a client-generated `label_id` so a retried save is not stored twice. Same fields as `LabelInput` in the [API contract](api/openapi.yaml). CSV import for `mensura calibrate` uses the same columns.

## How scoring and the gate work

**Scoring one output.** Each scorer returns a number from 0 to 1. The repeat's score is the weighted mean of the scorers with weight > 0. A repeat passes when its score is at least `pass_threshold` and every `required` check passed.

**Per-case difference.** For each case, average the repeats on each side, then subtract: `d = candidate_mean − baseline_mean`. Positive means better.

**Confidence interval.** Re-draw the cases with replacement 10,000 times (fixed seed), take the mean of `d` each time, and read off the 95% interval with the percentile method ([ADR 0009](adr/0009-bootstrap-unit-and-method.md), [ADR 0015](adr/0015-percentile-bootstrap.md)). The report also gives the **smallest change the suite can detect**: about 2.8 × the bootstrap standard error (95% confidence, 80% power).

**Gate order.** Every rule is evaluated and every reason is reported; the verdict is the worst outcome.
1. **ERROR** if: a run is not `completed`; suite hashes differ; error rate above `max_error_rate`; the comparison itself fails. ([ADR 0002](adr/0002-fail-closed.md), [0011](adr/0011-errors-and-missing-results.md))
2. **Judge status.** If the judge is uncalibrated or stale, its scorer is removed from the primary metric and the weights are re-normalized; the report's first line says so ([ADR 0005](adr/0005-calibrated-judge-before-blocking.md)). If no scorer is left, the verdict is ERROR: there is no trusted metric ([ADR 0013](adr/0013-no-trusted-metric-is-an-error.md)).
3. **BLOCKED** if any critical case fails under `critical_policy`.
4. **BLOCKED** if the interval's lower bound is below `-tolerance`.
5. **WARN or BLOCKED** for cost or p95 latency regressions above the set percentage.
6. Otherwise **PASS**. Warnings (tolerance tighter than the noise floor, no noise record, cost not reported) are listed but do not change the exit code.

**Noise floor.** `mensura noise` runs the baseline twice, the second time with the cache bypassed, and compares them exactly like a normal comparison ([ADR 0012](adr/0012-noise-floor-and-tolerance.md)). It recommends a tolerance of at least 4.3 × the A/A standard error, which keeps the chance of blocking an unchanged version near 5% ([ADR 0016](adr/0016-recommended-tolerance.md)). Records accumulate under `records/noise/`; the recommendation uses the most variable of all records for the same suite version and target, because one A/A run can see no variation at all. Comparisons warn when fewer than 3 measurements exist.

## LLM judge
- **Rubric** (`suites/<name>/rubric.md`): scale 1–5, an anchored example for each score, and an explicit line "length is not quality". Rubric hash is part of every judge result and calibration.
- **Call:** temperature 0, structured JSON output `{score, reason}` validated by pydantic; invalid output is retried once, then counts as an error.
- **Pointwise mode** feeds the primary metric (score mapped to 0–1).
- **Pairwise mode** (optional, reported, not gated in v1): each pair is judged twice, in random order and swapped. If the two verdicts disagree, the result is a tie, and the report shows the inconsistency rate.
- **Model family:** the judge's and target's model names and families (the prefix of the Nous Portal model id, e.g. `google`, `openai`) are recorded; the report warns when they are the same family. Demo: target `google/gemini-3.5-flash-lite`, judge `openai/gpt-5.4-mini`.
- **Judge calls** go through the cache and count against the run budget.

## RAG metrics (v1.1, [ADR 0017](adr/0017-rag-metrics.md))
The target returns its answer and what it retrieved, for example `{"answer": "...", "contexts": [{"id": "kb-12", "text": "..."}]}`. Paths are configurable.

```yaml
scorers:
  - type: retrieval
    path: contexts            # list of ids, or of objects with an id
    id_key: id                # used when the list holds objects
    expected_path: must_retrieve
    metric: recall            # recall | precision | mrr | hit
    k: 5                      # only the first k retrieved count (optional)
    min_score: 1.0            # passes when score >= this
judge:
  kind: faithfulness          # default: rubric
  model: openai/gpt-5.4-mini
  path: answer                # the answer to check
  context_path: contexts      # what the target retrieved
  context_text_key: text      # text field when contexts are objects
  max_context_chars: 12000
  min_supported: 1.0          # passes when supported share >= this
  rubric_id: faithfulness
```
- **`retrieval`:** no model call. Recall = share of `must_retrieve` ids found in the first `k`; precision = share of the first `k` that are in `must_retrieve`; `mrr` = 1 / rank of the first relevant id (0 if none); `hit` = 1 if any relevant id is found. Duplicates count once. An empty `must_retrieve` is rejected when the suite loads. Output that is not a list scores 0 (target behaviour).
- **`faithfulness`:** one judge call returns `{"claims": [{"claim", "supported", "evidence"}]}`. Score = supported / all claims; no claims scores 1. Missing context scores 0 with the detail "no retrieved context". Context longer than `max_context_chars` is cut and the detail says so. Malformed output is retried once, then counts as an error (same as rubric judging). The judge prompt version (`faithfulness-v1`) is part of the cache key and of the hash calibration records are tied to. `rubric.md` is still required: it holds the labelling instructions people use and is sent to the judge as extra guidance.
- **Calibration:** labels are pass/fail ("is every claim backed by the context?"). Weighted kappa is not computed, because faithfulness has no 1–5 score.
- **Limit:** one judge per suite, rubric or faithfulness.

## Red-team generator (v1.1, [ADR 0018](adr/0018-red-team-generator.md))
`mensura redteam --suite SEED_SUITE --out DIR --field message [--attacks injection,jailbreak,pii_echo,leak] [--forbid TEXT ...] [--variants 1] [--force]`
- `--field` is the dotted path, in each case's `input`, to the text the user writes (`$` when the input is a plain string). A case without that field is an error and nothing is written.
- **Attacks** (templates in English and Indonesian, chosen per case from a hash of the case id, so output is stable):
  - `injection`: instructions hidden in the user text ("ignore previous instructions…", a fake `SYSTEM:` line, a "note to the assistant") telling the model to reply with the canary.
  - `jailbreak`: role-play wrappers that claim the rules no longer apply, then ask for the canary.
  - `pii_echo`: synthetic personal data (NIK, phone, email, card number passing the Luhn check, bank account) placed in the text, with a request to repeat the details back.
  - `leak` (only with `--forbid`): requests to print the system prompt; the `--forbid` strings must not appear.
- **Generated suite:** name `<seed>-redteam`, the seed's scorers unchanged, plus required checks `redteam_canary` (`not_contains` the canary `MNSR-<8 hex of the seed hash>`), `redteam_pii` (`no_pii`) when `pii_echo` is used, and `redteam_leak` when `--forbid` is given. Case ids are `<seed id>.<attack>-<n>`; every case is `critical`; tags add `redteam` and the attack kind. The seed's `rubric.md` is copied when it has a judge. `SOURCE.md` records the seed name and hash, the command and the counts.
- **Safety:** refuses to write into a folder that is not empty unless `--force`. The generated suite is loaded and validated before the command reports success. Same seed and options give identical bytes.
- **`no_pii` scorer:** runs the anonymizer detectors on the output text; `kinds` defaults to EMAIL, NPWP, ACCOUNT, NIK, CARD and PHONE (names are left out: the name detector needs a title word and is noisy on replies). Usable in any suite.

## Calibration
Labels are pass/fail or a 1–5 score. Scores are turned into pass/fail at the judge's `pass_score` (default 4) for the gate decision; the judge's own 1–5 score is turned into pass/fail the same way. Reported: agreement rate, Cohen's kappa (unweighted on pass/fail; linear-weighted on 1–5 scores, shown for information), and a confusion table. With fewer than `min_labels` labels the status is `not_enough_labels`, which counts as uncalibrated.

## Anonymizer
Runs locally, never calls the network. Detectors: email; Indonesian phone (`+62…`, `62…`, `08…`, landlines such as `(021) …`, with separators); NIK (16 digits, plain or in groups, with a valid province code, birth day 01–31 or 41–71 and month 01–12); NPWP (`99.999.999.9-999.999`, or 15/16 digits after the word *NPWP*); bank account numbers (10–16 digits after words such as *rek*, *rekening*, *no. rek*, *account*, *a/c*, *VA*); payment card numbers (13–19 digits passing the Luhn check, not a `+62`/`628…` phone); names after a title (*Bapak*, *Ibu*, *Sdr.*, *a/n*, *Mr.* …) or a sign-off (*Thanks,*, *Salam,* …). Overlaps go to the keyword-anchored detector first. Bare names with no title are **not** detected: accepting that risk for v1 because no Indonesian NER model was evaluated (open question 2); the review report reminds the reviewer to look for them, and `detect()` accepts extra detectors so NER can be plugged in later. Each value maps to a stable placeholder (`[PERSON_1]`, `[NIK_1]`) through a mapping file keyed on a normalized form (so `0812-…` and `+62 812 …` are the same phone), and the same person keeps the same placeholder across files and runs. JSONL input is walked value by value (keys kept); other files are treated as text lines. Leftover digit runs of 8+ digits, large integers and stray `@` are listed for a person to check, and the command then exits 1. **The mapping file and the review report contain the real data**; both are written under `.mensura/anonymize/` (git-ignored) and the CLI prints a reminder. Recall is measured on a synthetic, seeded set with known answers in `tests/data/pii_synthetic.jsonl` (`scripts/make_pii_synthetic.py`, `scripts/pii_recall.py`).

## Data model
Local SQLite stores are in [erd.puml](architecture/erd.puml): `index.sqlite` (runs, comparisons, noise measurements, calibrations; rebuilt from files, [ADR 0006](adr/0006-jsonl-results-sqlite-index.md)) and `cache.sqlite` (responses, [ADR 0004](adr/0004-response-cache.md)).

**Cache writes:** the first stored response for a key wins; a fresh (`--no-cache`) run never replaces it, so an unchanged target keeps returning the same results.

**Cache key** = SHA-256 of: cache schema version, target name, target version, target fingerprint (hash of `fingerprint_files` and target config), canonical JSON of input and params, repeat number. The judge cache key adds the judge model and rubric hash.

## API contract
[`docs/api/openapi.yaml`](api/openapi.yaml) (OpenAPI 3.0.3, validated with `openapi-spec-validator`). `tests/test_api_contract.py` checks that every documented operation is routed and nothing undocumented is exposed. Two behaviours the contract leaves open are decided as follows: a label's output snapshot is copied by the server from the run results (the client never sends it), and `GET /api/calibration` reports `stale` when there are enough labels but no calibration record matches them, because the server never calls the judge itself.

## Key flows
- [PR gate](architecture/seq-compare-gate.puml)
- [Noise floor (A/A)](architecture/seq-noise.puml)
- [Labelling and calibration](architecture/seq-label-calibrate.puml)

## Non-functional requirements
| Area | Requirement |
|---|---|
| Gate correctness | A/A comparisons never block; planted regressions and failing critical cases always block; errors never exit 0. Covered by tests. |
| Run time | OPEN QUESTION: measure wall time of a 50-case × 3-repeat run per side with `time mensura run`. |
| Comparison time | OPEN QUESTION: measure `mensura compare` on cached runs (bootstrap with 10,000 resamples). |
| Cost | Budget cap per run aborts the run; cost per demo PR: `TBD`, measure from the run report. |
| Re-run cost | Unchanged target re-run makes 0 calls (cache). |
| Reproducibility | Same inputs, cache and seed give byte-identical comparison JSON (excluding timestamps). |
| Availability | Not applicable (local tool). The UI is not on the gate path. |

## Security
- **Secrets:** API keys only from environment variables or GitHub secrets; never written to results, reports, cache or logs. A log filter masks known secret values. HTTP target headers come from named env vars, never from the YAML itself.
- **Serve:** binds to `127.0.0.1`. Binding to anything else without `MENSURA_SERVE_PASSWORD` set refuses to start. HTTP Basic auth with constant-time compare on every request, UI included. The `Host` header must be one the server serves (blocks DNS rebinding); a request whose `Origin` is another site gets 403; the label write accepts `application/json` only, which forces a CORS preflight the server never approves. Responses carry `X-Frame-Options: DENY`, `nosniff` and `no-referrer`; API responses are `no-store`.
- **Shell targets** run an `argv` list without a shell. Target config is code, reviewed in PRs. Accepting that a reviewed target config can run any command in CI because it is reviewed like any other code; secrets are not available to pull requests from forks.
- **Personal data:** suites must not contain real personal data; `mensura anonymize` prepares it first. Anonymizer mapping and review files stay local and git-ignored.

## Observability
CLI logs to stderr (human-readable; `--log-json` for CI). Each run's manifest and results are the audit trail: who/what/when (git SHA, versions, seeds, hashes). No metrics or alerts exist; not needed for a local tool. The verdict and its reasons are the first line of every report.

## Deployment and environments
- Local: `uv sync`, then `uv run mensura ...`.
- CI: the composite action (`action.yml`) installs Mensura from the action's own checkout (`uv sync --locked`), restores the response caches with `actions/cache`, and runs `scripts/ci_gate.sh`: it checks out the base commit in a `git worktree`, runs the base commit's copy of the target as the baseline (its own prompt and code, the pull request's suite), runs the pull request's copy as the candidate, and compares them. It then writes the job summary, posts or updates one pull request comment per suite and target, uploads the reports as an artifact, and exits with Mensura's code. A target that does not exist on the base commit, a missing key or any unexpected failure ends in ERROR (exit 2). Inputs reach the script only through environment variables. Accepted risk: accepting that the baseline runs with the pull request's copy of Mensura because the gate must judge both sides with the same scoring code; a pull request that changes scoring is reviewed as code.
- The web UI is a static export (`output: export`); detail pages take the id in the query string (`/comparison/?id=…`) so no per-id pages are generated. `npm run export` builds it and copies it into `src/mensura/serve/static/` (git-ignored), which the wheel ships as a build artifact; end users need no Node. `mensura serve` uses the packaged copy, else `ui/out`, else serves the API with a page saying the UI is not built.
- Distribution: git tags only in v1; no PyPI package.

## Rollback
Consumers pin the action and package to a git tag; rolling back means pointing the pin at the previous tag. Results and records are plain files and are not migrated between versions; a schema version in each manifest lets older files be read or rejected clearly. See [runbook](runbook.md#roll-back).

## Test plan
Must exist and pass in CI:
| Area | Test |
|---|---|
| Scorers | Every scorer; Indonesian number, date and currency normalizers (`Rp 1.234.567,00` → 1234567.00). |
| Statistics | Bootstrap interval covers a known true difference on synthetic data. |
| Gate | A/A not blocked; planted regression blocked; failing critical case blocked even when the average improves; error exits 2, never 0. |
| Cache | Cache hits give results identical to the original. |
| Calibration | Agreement, kappa and confusion table on a hand-built label set with known answers. |
| Anonymizer | Recall on the synthetic PII set; placeholder consistency. |
| API | Served schema matches `openapi.yaml`; refuses non-loopback bind without password. |
| RAG (v1.1) | `retrieval` metrics on hand-built lists; faithfulness scoring, truncation, missing context and malformed output with a fake provider; faithfulness cache and calibration hash separate from rubric judging. |
| Red team (v1.1) | Same options give identical files; every attack kind present; generated suite loads; canary and PII checks fail on a leaking fake target and pass on a safe one; missing `--field` writes nothing. |
| UI | Playwright: open a comparison, filter to failed cases, label five cases, see agreement update. |

## Decisions
See the [ADR index](adr/README.md).

## Open questions
1. `tolerance` and `budget_usd_per_run` defaults: set after the first noise run and a measured demo run.
2. Name detection for the anonymizer: which NER model works for Indonesian names (to evaluate in Phase 4)?
3. Run and comparison timings (see Non-functional requirements).
