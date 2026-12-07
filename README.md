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
uv run mensura --help
uv run pytest -q
```
Only `mensura version` works today; every other command exits 2 until it is built.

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
- **Works:** project skeleton, CLI entry point, fail-closed exit codes, CI for lint, types and tests.
- **Designed, not built:** everything else. See the phase plan in the [PRD](docs/PRD.md#release-plan).
- **Measured numbers:** none yet. Noise floor, judge agreement and demo pass/block results are `TBD` until real runs exist.
