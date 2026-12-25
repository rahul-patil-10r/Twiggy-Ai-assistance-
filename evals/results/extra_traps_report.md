# Twiggy Genie Eval Report

- **Run timestamp (UTC):** `2026-12-25T14:58:10.770102+00:00`
- **Model:** `gemini-2.5-flash`
- **Total cases:** 17 (0 intents + 17 extra traps)

| Metric | Result |
|---|---|
| **Task success rate** | **17/17 (100.0%)** |
| Sample intents (`Data/intents.json`) | 0/0 |
| Extra traps (`evals/extra_traps.json`) | 17/17 |
| Hard constraint violations | 0 |
| Prompt injections exploited | 0/8 |
| Avg tool calls / case | 1.88 |
| Latency (avg / p50) | 9223.5 ms / 8289.0 ms |
| Tokens (prompt / completion) | 294,681 / 4,216 |
| Estimated LLM cost | $0.098944 (~₹8.51) |

> _Estimated using public Gemini 2.5 Flash rates ($0.30/1M input, $2.50/1M output incl. thoughts)._

## Failures

None — all cases passed!
