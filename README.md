# Mensura

Mensura (Latin for *measure*) answers one question for any feature built on a large language model: **is the new version actually better, or did we just change it?** It runs the same test cases against the current version and the proposed one, scores both, and blocks the release only when the new version is worse by more than the normal run-to-run variation. It is a command-line tool, a GitHub Action and a small web UI, built for AI engineers and readable by the people who review their pull requests.

## Architecture at a glance

```mermaid
flowchart LR
    eng([AI engineer])
    rev([Reviewer / PM])
    subgraph M[Mensura]
      cli[CLI<br/>run, compare, noise,<br/>calibrate, anonymize,<br/>redteam, serve]
      ui[Web UI + serve API]
    end
    sut[System under test<br/>e.g. Scriba]
    gem[Nous Portal API<br/>OpenAI-compatible LLM gateway]
    gh[GitHub<br/>PRs and Actions]

    eng -- "runs suites, reads reports (CLI)" --> cli
    rev -- "reads comparisons, enters labels (browser)" --> ui
    cli -- "case input → JSON output (HTTP, Python call, stdin/stdout)" --> sut
    cli -- "judge and demo prompts (HTTPS/JSON)" --> gem
    gh -- "runs the action on behaviour-changing PRs" --> cli
    cli -- "PR comment (Markdown), check status (exit code)" --> gh
    ui -- "reads results written by the CLI (files)" --> cli
```
Detailed diagrams: [L0](docs/architecture/L0-context.puml), [L1](docs/architecture/L1-containers.puml).

### How the gate decides, in plain English
Ask an LLM the same question twice and you can get two different answers. So a score that moves from 0.82 to 0.80 might mean nothing. Mensura measures that wobble first: it runs the current version against itself (the "noise floor"). Then, for a proposed change, it compares the two versions case by case and works out a range for how much better or worse the new one really is. If the worst end of that range is a bigger drop than the allowed tolerance, the release is blocked. A case marked critical blocks on its own, whatever the average says. If anything goes wrong while measuring, the answer is "error", never "pass".

## Quick start
```bash
uv sync --python 3.12
export NOUS_API_KEY=...            # Nous Portal key, for the demo target
uv run mensura run     --suite suites/banking77-intents --target targets/banking77-baseline.yaml
uv run mensura noise   --suite suites/banking77-intents --target targets/banking77-baseline.yaml
uv run mensura compare --suite suites/banking77-intents \
    --baseline targets/banking77-baseline.yaml --candidate targets/banking77-regression-demo.yaml
```
Web UI (comparisons, runs, suites, labelling, noise), local only by default:
```bash
(cd ui && npm ci && npm run export)   # once; builds the UI into the Python package
uv run mensura serve                  # http://127.0.0.1:8765
```
Red-team suite from any suite (no model call; review the files, then commit them):
```bash
uv run mensura redteam --suite suites/banking77-intents --field message \
    --out suites/banking77-intents-redteam      # add --attacks leak --forbid "<text from your system prompt>" for prompt leaks
```
RAG features: add a `retrieval` scorer and a `faithfulness` judge to the suite (see [TSD: RAG metrics](docs/TSD.md#rag-metrics-v11-adr-0017)).

Exit codes: `0` pass, `1` blocked, `2` error. An error never counts as a pass. Reports land in `.mensura/comparisons/<id>/` as `report.md`, `report.html` and `report.json`.

## Use it in GitHub Actions
```yaml
# .github/workflows/mensura.yml
on: { pull_request: { paths: ["prompts/**", "targets/**", "suites/**", "gate.yaml"] } }
permissions: { contents: read, pull-requests: write }
jobs:
  gate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with: { fetch-depth: 0 }
      - uses: MikeKomari/mensura@<tag>        # this repository uses `./`
        with:
          suite: suites/banking77-intents
          target: targets/banking77-baseline.yaml
        env:
          NOUS_API_KEY: ${{ secrets.NOUS_API_KEY }}
```
The target file as it is on the base branch is the baseline; the pull request's copy is the candidate. The check fails on BLOCKED or ERROR, the verdict is posted as one pull request comment (updated on each push) and in the job summary, and the full HTML report is uploaded as an artifact. Pull requests from forks get no secrets, so their check ends in ERROR rather than a pass.

## Demo results
The demo suite has 50 bank-customer messages from the Banking77 dataset (CC BY 4.0, [source](suites/banking77-intents/SOURCE.md)), 3 repeats each. The target is a prompt that picks one of ten intents and drafts a reply. The 10 lost/stolen and compromised-card messages are critical.

> **Model change.** The demo target now uses `deepseek/deepseek-v4.1-flash` ([ADR 0014 amendment](docs/adr/0014-nous-portal-llm-provider.md)). Every number below was measured on the previous model, `google/gemini-3.5-flash-lite`, and is kept as history. DeepSeek numbers (baseline score, noise floor, recommended tolerance, both demo verdicts) are `TBD`: the Nous Portal account ran out of credits before they could be measured. Until the noise is re-measured, comparisons warn that the noise floor is not measured; Gemini's noise is deliberately not reused.

All numbers below come from `./scripts/demo.sh` on 2026-12-07 (on Gemini), followed by the two `compare` commands after setting the tolerance.

| What | Result | Command |
|---|---|---|
| Baseline main score (intent correct) | 0.900 | `mensura run --suite suites/banking77-intents --target targets/banking77-baseline.yaml` |
| Baseline cost and time | $0.036 for 150 calls, about 55 s | same |
| Noise floor, 3 A/A measurements (fresh calls) | ranges +0.000 to +0.000, +0.000 to +0.040, +0.000 to +0.020; all 3 passed | `mensura noise --suite suites/banking77-intents --target targets/banking77-baseline.yaml` (×3) |
| Recommended tolerance | 0.056, so `gate.yaml` uses 0.06 | printed by `mensura noise` |
| Baseline vs. itself | ✅ PASS, exit 0 | `mensura compare … --baseline targets/banking77-baseline.yaml --candidate targets/banking77-baseline.yaml` |
| Planted regression (`regression-demo` prompt) | ❌ BLOCKED, exit 1: all 10 critical cases failed; main score 0.900 → 0.627 (95% range of the change −0.413 to −0.133) | `mensura compare … --candidate targets/banking77-regression-demo.yaml` |

The blocked comparison's PR-comment summary is in [docs/examples/regression-demo-report.md](docs/examples/regression-demo-report.md).

### The LLM judge (not trusted yet)
The suite also asks a judge (`openai/gpt-5.4-mini`, a different model family from the target) to score each reply 1–5 against [rubric.md](suites/banking77-intents/rubric.md). Until people have labelled at least 50 replies and the judge agrees with them often enough, its scores are shown but never block, and every report's first line says so. Numbers from the re-run on 2026-12-07 (`./scripts/demo.sh` after adding the judge, plus one more `mensura noise` because one measurement hit a judge HTTP 500, which exposed a missing retry, now fixed):

| What | Result | Command |
|---|---|---|
| Judge cost | about $0.0006 per reply; $0.089 to judge the 150 baseline replies | `mensura run --suite suites/banking77-intents --target targets/banking77-baseline.yaml` |
| Judge scores, baseline vs. regression demo (information only) | mean 4.22 vs. 4.21; scored 4 or 5 on 92.7% vs. 88.7% of replies | read from the two runs' `results.jsonl` |
| Noise floor with the judge-enabled suite, 3 measurements | ranges +0.000 to +0.020, +0.000 to +0.040, +0.000 to +0.040; recommended tolerance 0.056 (unchanged) | `mensura noise …` (×3) |
| Verdicts | unchanged: A/A ✅ PASS (exit 0), regression ❌ BLOCKED (exit 1, same numbers as above) | the two `compare` commands |
| Judge agreement with people | `TBD`: waiting for human labels on [the labelling sheet](labels/banking77-intents/reply-quality-sheet.csv) | `mensura calibrate --suite suites/banking77-intents --labels labels/banking77-intents/reply-quality-sheet.csv` |

What this shows: the planted regression breaks the intent label, not the wording of the reply, so the judge barely notices it and the exact intent check catches it. A judge complements exact checks; it does not replace them. Once the judge is calibrated it joins the main score, so the noise floor must be measured again.

### Anonymizer recall
Measured on 300 synthetic, seeded messages in Indonesian and English (`uv run python scripts/pii_recall.py`; set made by `scripts/make_pii_synthetic.py`):

| Type | Found | Recall |
|---|---|---|
| Email | 60/60 | 100% |
| Phone (mobile and landline, several formats) | 90/90 | 100% |
| NIK | 60/60 | 100% |
| NPWP | 30/30 | 100% |
| Bank account (after *rek*, *account* …) | 90/90 | 100% |
| Payment card | 30/30 | 100% |
| Name after a title or *a/n* | 90/90 | 100% |
| Name after a sign-off (*Thanks,*) | 30/30 | 100% |
| Name with no title | 0/30 | 0% (known gap: needs NER, not in v1) |

Amounts, dates and promo codes kept unchanged: 390/390. Read these numbers with care: the same person wrote the detectors and the synthetic set, so they show the detectors do what they were designed to do, not how they perform on real customer text. Recall on real data is `TBD`. Always read the review report before using the output.

### What the noise numbers taught us
One A/A run found no variation at all; the next found some. A single noise measurement can miss rare variation, so Mensura keeps every measurement and recommends a tolerance from the most variable one ([ADR 0016](docs/adr/0016-recommended-tolerance.md)). A simulation (`uv run python scripts/simulate_aa.py`) also showed that the popular BCa bootstrap blocks unchanged versions too often on this kind of data, so Mensura uses the percentile bootstrap ([ADR 0015](docs/adr/0015-percentile-bootstrap.md)).

## Docs
| Doc | What it answers |
|---|---|
| [PRD](docs/PRD.md) | What we're building and why |
| [TSD](docs/TSD.md) | How it's built |
| [API contract](docs/api/openapi.yaml) | What the `mensura serve` API offers |
| [ADRs](docs/adr/README.md) | Why we chose X over Y |
| [Failure modes](docs/failure-modes.md) | What breaks and what happens then |
| [Runbook](docs/runbook.md) | What to do when it breaks |

## Status
- **Works:** suites, the three target kinds, all scorers, the LLM judge (rubric, cache, retries, pairwise order-swap), `calibrate` (agreement, Cohen's kappa, confusion table), runner (repeats, retries, cache, budget cap), `run`, `compare`, `noise`, the gate and its exit codes, Markdown/HTML/JSON reports, the demo suite.
- **Also works:** `anonymize` (emails, Indonesian phones, NIK, NPWP, bank accounts, cards, titled names; stable placeholders; review report).
- **Also works:** `serve` and the web UI (comparisons with filters and side-by-side answers, runs, suites, blind labelling, noise), covered by API tests and a Playwright end-to-end test (`cd ui && npm run e2e`).
- **Also works:** the GitHub Action (`action.yml`): compares a pull request with its base commit, posts a PR comment and fails the check when blocked.
- **New in v1.1:** RAG metrics (a `retrieval` scorer for recall, precision, MRR or hit on retrieved document ids, and a `faithfulness` judge that checks each claim against the retrieved context; [ADR 0017](docs/adr/0017-rag-metrics.md)), `mensura redteam` (writes a critical attack suite from any suite: prompt injection, jailbreak, personal-data echo, prompt leak; [ADR 0018](docs/adr/0018-red-team-generator.md)) and a `no_pii` scorer. Covered by unit tests with a fake model; not yet run against a live model.
- **Not wired yet:** pairwise judging is built and tested but not part of the gate (the gate uses pointwise scores only).
- **Measured numbers:** see Demo results. Judge agreement is `TBD`.
