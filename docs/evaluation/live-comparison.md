# Phase 6 architecture comparison

Experiment 20261127T075628Z-daea227e
Recorded runs 90 / 90. Pytest exit code 1.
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
| boundary | samples | 3 | 3 | 0 |
| boundary | success_rate | 100 | 100 | 0 |

## live

| Group | Metric | Simple | Multi | Multi − Simple |
|---|---|---:|---:|---:|
| overall | samples | 27 | 27 | 0 |
| overall | success_rate | 100 | 96.3 | -3.704 |
| overall | mean_ms | 7741 | 6569 | -1172 |
| overall | p50_ms | 7359 | 4844 | -2515 |
| overall | p95_ms | 1.22e+04 | 1.373e+04 | 1532 |
| overall | mean_tokens | 979.7 | — | — |
| overall | mean_cost | 0.0004133 | — | — |
| overall | cost_per_success | 0.0004133 | — | — |
| overall | max_ms | 2.953e+04 | 1.405e+04 | -1.548e+04 |
| overall | mean_llm_calls | 1.333 | 1.407 | 0.07407 |
| overall | mean_mcp_ms | 0 | 40 | 40 |
| overall | mean_rag_ms | 538.7 | 684 | 145.3 |
| simple | samples | 15 | 15 | 0 |
| simple | success_rate | 100 | 100 | 0 |
| complex | samples | 12 | 12 | 0 |
| complex | success_rate | 100 | 91.67 | -8.333 |
| boundary | samples | 15 | 15 | 0 |
| boundary | success_rate | 86.67 | 93.33 | 6.667 |
| approval_execution | samples | 6 | 6 | 0 |
| approval_execution | success_rate | 100 | 100 | 0 |
| customer_analysis | samples | 6 | 6 | 0 |
| customer_analysis | success_rate | 100 | 100 | 0 |
| knowledge_qa | samples | 3 | 3 | 0 |
| knowledge_qa | success_rate | 100 | 100 | 0 |
| meeting_followup | samples | 6 | 6 | 0 |
| meeting_followup | success_rate | 100 | 100 | 0 |
| product_matching | samples | 3 | 3 | 0 |
| product_matching | success_rate | 100 | 66.67 | -33.33 |
| visit_preparation | samples | 3 | 3 | 0 |
| visit_preparation | success_rate | 100 | 100 | 0 |

