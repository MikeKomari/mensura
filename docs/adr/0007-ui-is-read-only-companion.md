# 0007. The web UI is a companion; the gate never depends on it

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
Reports must be readable by people who do not use the command line, and human labels are easiest to collect in a browser. But a release gate that needs a running web server is fragile.

## Decision
We chose **a static Next.js app served by `mensura serve`** over **a separate frontend server or a hosted service**. The UI reads runs and comparisons and writes only human labels. It cannot run or edit suites. The CLI and CI stay the source of truth.

## Alternatives considered
| Option | Why not |
|---|---|
| Separate Next.js server | Two processes and two runtimes to start; more to break. |
| HTML reports only | No labelling screen; no view across runs. |

## Consequences
- Good: one command; the gate works with the UI switched off.
- Bad: needs a Node toolchain at build time to produce the static files.
- Accepted risk: accepting a Node build step in CI because the built files ship inside the Python package and users never need Node.
