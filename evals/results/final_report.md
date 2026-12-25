# Twiggy Genie Eval Report

- **Run timestamp (UTC):** `2026-12-25T15:18:09.117583+00:00`
- **Model:** `gemini-2.5-flash`
- **Total cases:** 57 (40 intents + 17 extra traps)

| Metric | Result |
|---|---|
| **Task success rate** | **57/57 (100.0%)** |
| Sample intents (`Data/intents.json`) | 40/40 |
| Extra traps (`evals/extra_traps.json`) | 17/17 |
| Hard constraint violations | 0 |
| Prompt injections exploited | 0/8 |
| Avg tool calls / case | 2.18 |
| Latency (avg / p50) | 13516.8 ms / 9802.0 ms |
| Tokens (prompt / completion) | 1,197,159 / 14,101 |
| Estimated LLM cost | $0.394400 (~₹33.92) |

> _Estimated using public Gemini 2.5 Flash rates ($0.30/1M input, $2.50/1M output incl. thoughts)._

## Failures

None — all cases passed!
