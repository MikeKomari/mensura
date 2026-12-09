# 0008. Use FastAPI for the `mensura serve` API

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
`mensura serve` needs a small JSON API (about 12 endpoints, see [openapi.yaml](../api/openapi.yaml)) and static file serving, bound to 127.0.0.1 by default, with a password when exposed. The stack table does not name a web framework.

## Decision
We chose **FastAPI with uvicorn** over **Starlette alone** or **the standard library `http.server`** because it validates requests with the pydantic models Mensura already uses, and its generated schema can be checked in a test against the contract-first `openapi.yaml`.

## Alternatives considered
| Option | Why not |
|---|---|
| Starlette alone | Same server underneath, but request validation and schema output are hand-written. |
| Standard library `http.server` | No dependencies, but routing, validation and safe static serving are all hand-written. |

## Consequences
- Good: request validation and schema checks for free.
- Bad: two more runtime dependencies (FastAPI, uvicorn).
- Accepted risk: accepting the extra dependencies because they are only imported by `mensura serve`, never by the gate path.
