# Phase 6 architecture comparison

Experiment 20261127T075322Z-4be06660
Recorded runs 17 / 18. Pytest exit code 1.
Boundary cases are excluded from overall and category results.
Mock calls have no billable usage. Missing usage or a missing price is reported as unavailable.

## fault-injected

| Group | Metric | Simple | Multi | Multi − Simple |
|---|---|---:|---:|---:|
| overall | samples | — | — | — |
| overall | success_rate | — | — | — |
| overall | mean_ms | — | — | — |
| overall | p50_ms | — | — | — |
| overall | p95_ms | — | — | — |
| overall | mean_tokens | — | — | — |
| overall | mean_cost | — | — | — |
| overall | cost_per_success | — | — | — |
| overall | max_ms | — | — | — |
| overall | mean_llm_calls | — | — | — |
| overall | mean_mcp_ms | — | — | — |
| overall | mean_rag_ms | — | — | — |
| simple | samples | — | — | — |
| simple | success_rate | — | — | — |
| complex | samples | — | — | — |
| complex | success_rate | — | — | — |
| boundary | samples | 1 | 1 | 0 |
| boundary | success_rate | 100 | 100 | 0 |

## live

| Group | Metric | Simple | Multi | Multi − Simple |
|---|---|---:|---:|---:|
| overall | samples | 6 | 7 | 1 |
| overall | success_rate | 100 | 100 | 0 |
| overall | mean_ms | 7266 | 7049 | -216.8 |
| overall | p50_ms | 4641 | 5312 | 671 |
| overall | p95_ms | 1.17e+04 | 1.333e+04 | 1625 |
| overall | mean_tokens | 964 | 978.4 | 14.43 |
| overall | mean_cost | 0.0004181 | 0.0004175 | -5.964e-07 |
| overall | cost_per_success | 0.0004181 | 0.0004175 | -5.964e-07 |
| overall | max_ms | 1.17e+04 | 1.333e+04 | 1625 |
| overall | mean_llm_calls | 1.333 | 1.429 | 0.09524 |
| overall | mean_mcp_ms | 0 | 46.86 | 46.86 |
| overall | mean_rag_ms | 677 | 830.4 | 153.4 |
| simple | samples | 4 | 4 | 0 |
| simple | success_rate | 100 | 100 | 0 |
| complex | samples | 2 | 3 | 1 |
| complex | success_rate | 100 | 100 | 0 |
| boundary | samples | 1 | 1 | 0 |
| boundary | success_rate | 100 | 0 | -100 |
| approval_execution | samples | 2 | 2 | 0 |
| approval_execution | success_rate | 100 | 100 | 0 |
| customer_analysis | samples | 1 | 1 | 0 |
| customer_analysis | success_rate | 100 | 100 | 0 |
| knowledge_qa | samples | 1 | 1 | 0 |
| knowledge_qa | success_rate | 100 | 100 | 0 |
| meeting_followup | samples | 1 | 1 | 0 |
| meeting_followup | success_rate | 100 | 100 | 0 |
| product_matching | samples | — | 1 | — |
| product_matching | success_rate | — | 100 | — |
| visit_preparation | samples | 1 | 1 | 0 |
| visit_preparation | success_rate | 100 | 100 | 0 |

