# 0014. Use the Nous Portal as the LLM provider

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
The brief named Gemini first, behind a small provider interface. The owner then chose the Nous Portal, an LLM gateway with an OpenAI-compatible chat-completions API that serves models from many families (Google, OpenAI, Anthropic, Qwen and others) with one key. Its responses include token usage and the request's cost.

## Decision
We chose **the Nous Portal, through one OpenAI-compatible provider class**, over **a Gemini-specific client**. The demo target uses `google/gemini-3.5-flash-lite` (keeps "Gemini first" for the system under test); the judge uses `openai/gpt-5.4-mini`, a different model family, as the bias controls require. Cost is taken from the response's `usage.cost` when present, otherwise from a price table.

## Alternatives considered
| Option | Why not |
|---|---|
| Gemini API directly | One family only, so the judge would share the target's family. |
| One client per vendor | More code and more keys for the same calls. |

## Consequences
- Good: one key, one client, any family for target or judge; exact cost per call.
- Bad: one gateway is a single point of failure for both target and judge.
- Accepted risk: accepting dependence on one gateway because an outage only makes runs ERROR (fail closed), never a wrong PASS; the provider interface keeps a direct client possible later.

## Amendment (2026-12-07)
The owner switched the demo target to `deepseek/deepseek-v4.1-flash`. Two reasons: it lists about 3× cheaper input and 5× cheaper output than `google/gemini-3.5-flash-lite` on the Portal, and the demo account ran out of credits mid-demo. The undated id is used because the Portal lists the dated snapshot (`deepseek/deepseek-v4.1-flash-1017`) without `temperature` support, and the target sends `temperature: 0`. Accepting that an undated id may change underneath us, because every run records the model the response reports, and noise measured on one model is never reused for another. The judge stays `openai/gpt-5.4-mini`, a different family from the target. Earlier demo numbers were measured on Gemini and are kept as history, labelled as such.
