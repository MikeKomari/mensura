# 0006. Results live in JSONL files; SQLite is only a rebuildable index

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
Results must be readable without Mensura, easy to archive as CI artifacts, and diffable. The UI needs fast filtering across many runs.

## Decision
We chose **JSONL files per run as the source of truth, plus a SQLite index derived from them** over **a database as the source of truth**. The index can be deleted and rebuilt from the files at any time.

## Alternatives considered
| Option | Why not |
|---|---|
| SQLite as source of truth | Harder to archive and inspect; a corrupt file loses results. |
| JSONL only, UI scans files | Slow once there are many runs. |

## Consequences
- Good: results survive index loss; CI uploads plain files.
- Bad: two places to keep in step; the index can lag behind the files.
- Accepted risk: accepting a briefly stale index because the gate reads only the files, never the index.
