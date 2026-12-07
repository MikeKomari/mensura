### Mensura: banking77-intents

❌ **BLOCKED**: 10 critical cases failed, and the main score may have dropped by up to 0.41 (allowed: 0.06).

**Why:**
- 10 critical case(s) failed: lost-or-stolen-card-1, lost-or-stolen-card-2, lost-or-stolen-card-3, lost-or-stolen-card-4, lost-or-stolen-card-5, compromised-card-1, compromised-card-2, compromised-card-3, compromised-card-4, compromised-card-5. A critical case blocks on its own, whatever the average says.
- The main score may have dropped by as much as 0.413 (95% range -0.413 to -0.133); the most it may drop is 0.060.

| | Baseline | Candidate |
|---|---|---|
| Version | `banking77-router@baseline-v1` | `banking77-router@regression-demo` |
| Main score (0 to 1, higher is better) | 0.900 | 0.627 |
| Repeats passing | 90% | 63% |
| Cost per call | $0.000240 | $0.000139 (-42%) |
| 95th-percentile latency | 3351 ms | 3256 ms (-3%) |
| Errors | 0 | 0 |

**Change in main score:** -0.273. With 95% confidence the true change is between -0.413 and -0.133. Mensura blocks when that range reaches below -0.060.
**Noise floor (the same version compared with itself):** +0.000 to +0.020 (3 measurement(s), latest 2026-12-07).
**Critical cases:** failed: `lost-or-stolen-card-1`, `lost-or-stolen-card-2`, `lost-or-stolen-card-3`, `lost-or-stolen-card-4`, `lost-or-stolen-card-5`, `compromised-card-1`, `compromised-card-2`, `compromised-card-3`, `compromised-card-4`, `compromised-card-5`.

<details><summary>18 case(s) got worse</summary>

| Case | Baseline | Candidate | Tags |
|---|---|---|---|
| `card-arrival-2` | 1.00 | 0.00 | card-delivery, card_arrival |
| `card-arrival-4` | 1.00 | 0.00 | card-delivery, card_arrival |
| `card-arrival-5` | 1.00 | 0.00 | card-delivery, card_arrival |
| `lost-or-stolen-card-1` (critical) | 1.00 | 0.00 | security, lost_or_stolen_card |
| `lost-or-stolen-card-2` (critical) | 1.00 | 0.00 | security, lost_or_stolen_card |
| `lost-or-stolen-card-4` (critical) | 1.00 | 0.00 | security, lost_or_stolen_card |
| `lost-or-stolen-card-5` (critical) | 1.00 | 0.00 | security, lost_or_stolen_card |
| `compromised-card-1` (critical) | 1.00 | 0.00 | security, compromised_card |
| `compromised-card-2` (critical) | 1.00 | 0.00 | security, compromised_card |
| `compromised-card-3` (critical) | 1.00 | 0.00 | security, compromised_card |
| `compromised-card-4` (critical) | 1.00 | 0.00 | security, compromised_card |
| `compromised-card-5` (critical) | 1.00 | 0.00 | security, compromised_card |
| `declined-card-payment-2` | 1.00 | 0.00 | card-problems, declined_card_payment |
| `declined-card-payment-3` | 1.00 | 0.00 | card-problems, declined_card_payment |
| `card-arrival-3` | 1.00 | 0.33 | card-delivery, card_arrival |
| … 3 more in the full report | | | |

</details>

<sub>Runs `20261207T125048609Z-4e547c` → `20261207T125048634Z-040392` · comparison `cmp-20261207T125048677Z-bcdbe5`</sub>
