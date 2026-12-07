# Mensura

Mensura (Latin for *measure*) answers one question for any feature built on a large language model: **is the new version actually better, or did we just change it?** It runs the same test cases against the current version and the proposed one, scores both, and blocks the release only when the new version is worse by more than the normal run-to-run variation. It is a command-line tool, a GitHub Action and a small web UI, built for AI engineers and readable by the people who review their pull requests.

## Architecture at a glance

```mermaid
flowchart LR
    eng([AI engineer])
    rev([Reviewer / PM])
    subgraph M[Mensura]
      cli[CLI<br/>run, compare, noise,<br/>calibrate, anonymize, serve]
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
Ask an LLM the same question twice and you can get two different answers. So a score that moves from 0.82 to 0.80 might mean nothing. Mensura measures that wobble first: it runs the current version against itself (the "noise floor"). Then, for a proposed change, it compares the two versions case by case and works out a range for how much better or worse the new one really is. If even the hopeful end of that range is worse than the allowed tolerance, the release is blocked. A case marked critical blocks on its own, whatever the average says. If anything goes wrong while measuring, the answer is "error", never "pass".

## Quick start
```bash
uv sync --python 3.12
export NOUS_API_KEY=...            # Nous Portal key, for the demo target
uv run mensura run     --suite suites/banking77-intents --target targets/banking77-baseline.yaml
uv run mensura noise   --suite suites/banking77-intents --target targets/banking77-baseline.yaml
uv run mensura compare --suite suites/banking77-intents \
    --baseline targets/banking77-baseline.yaml --candidate targets/banking77-regression-demo.yaml
```
Exit codes: `0` pass, `1` blocked, `2` error. An error never counts as a pass. Reports land in `.mensura/comparisons/<id>/` as `report.md`, `report.html` and `report.json`.

## Demo results
The demo suite has 50 bank-customer messages from the Banking77 dataset (CC BY 4.0, [source](suites/banking77-intents/SOURCE.md)), 3 repeats each. The target is a prompt on `google/gemini-3.5-flash-lite` that picks one of ten intents and drafts a reply. The 10 lost/stolen and compromised-card messages are critical. All numbers below come from `./scripts/demo.sh` on 2026-12-07, followed by the two `compare` commands after setting the tolerance.

| What | Result | Command |
|---|---|---|
| Baseline main score (intent correct) | 0.900 | `mensura run --suite suites/banking77-intents --target targets/banking77-baseline.yaml` |
| Baseline cost and time | $0.036 for 150 calls, about 55 s | same |
| Noise floor, 3 A/A measurements (fresh calls) | ranges +0.000 to +0.000, +0.000 to +0.040, +0.000 to +0.020; all 3 passed | `mensura noise --suite suites/banking77-intents --target targets/banking77-baseline.yaml` (×3) |
| Recommended tolerance | 0.056, so `gate.yaml` uses 0.06 | printed by `mensura noise` |
| Baseline vs. itself | ✅ PASS, exit 0 | `mensura compare … --baseline targets/banking77-baseline.yaml --candidate targets/banking77-baseline.yaml` |
| Planted regression (`regression-demo` prompt) | ❌ BLOCKED, exit 1: all 10 critical cases failed; main score 0.900 → 0.627 (95% range of the change −0.413 to −0.133) | `mensura compare … --candidate targets/banking77-regression-demo.yaml` |

The blocked comparison's PR-comment summary is in [docs/examples/regression-demo-report.md](docs/examples/regression-demo-report.md). Judge agreement: `TBD` (needs human labels, Phase 3).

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
- **Works:** suites, the three target kinds, all non-judge scorers, runner (repeats, retries, cache, budget cap), `run`, `compare`, `noise`, the gate and its exit codes, Markdown/HTML/JSON reports, the demo suite.
- **Not built yet:** LLM judge and `calibrate` (Phase 3), `anonymize` (Phase 4), `serve` and the web UI (Phase 5), the GitHub Action (Phase 6).
- **Measured numbers:** see Demo results. Judge agreement is `TBD`.
