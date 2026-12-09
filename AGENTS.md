# Agent guide

- Python 3.12 with `uv`. Before claiming work is done, run: `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest -q`.
- Never invent results. Every number in docs or reports comes from a run that was executed, with the command next to it; otherwise write `TBD`.
- Fail closed: any path that cannot reach a trustworthy verdict exits 2, never 0.
- Never commit API keys, `.env`, `.mensura/`, or real personal data.

<!-- design-docs:start (managed by the design-docs skill; edit outside these markers) -->
## Design docs and decisions

- Before changing code, configuration, infrastructure or docs, read the ADR index at `docs/adr/README.md` and any ADR related to the area you are touching. Accepted ADRs are binding.
- If a requested change conflicts with an Accepted ADR, the TSD or the PRD, **stop and ask the user before writing anything.** Name the ADR or doc section, quote what it decided, and explain how the request differs.
- Never edit the decision of an Accepted ADR. To change a decision, propose a new ADR that supersedes it, and mark the old one `Superseded by NNNN` only after the user agrees.
- When a change alters behaviour, interfaces, deployment or failure handling, update the affected docs (TSD, diagrams, failure modes, runbook) in the same change.
- Do not write example or hypothetical postmortems. Postmortems record real incidents only.

| Doc | Path |
|---|---|
| ADR index | docs/adr/README.md |
| TSD | docs/TSD.md |
| PRD | docs/PRD.md |
| API contract | docs/api/openapi.yaml |
| Failure modes | docs/failure-modes.md |
| Runbook | docs/runbook.md |
<!-- design-docs:end -->
