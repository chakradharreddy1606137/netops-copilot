# NetOps Copilot eval: 2026-12-21 23:48

Model `gemini-3.5-flash-lite` (gemini), effort `medium`, 3 scenarios scored.

| Metric | Value |
|---|---|
| Root-cause accuracy | 100.0% |
| Exact fault location | 100.0% |
| Proposed fix verified working | 100.0% |
| Changes that passed safety checks | 100.0% |
| Extra (wrong) findings | 0 |
| Runs with errors | 0 |
| Avg tool calls per incident | 21 |
| Median / p90 time to diagnosis | 76.1 s / 76.1 s |
| Avg cost per incident | $0.0 |

## Per scenario

| Scenario | Root cause | Location | Fix works | Tools | Time (s) |
|---|---|---|---|---|---|
| interface_shutdown-R2-Gi1 | yes | yes | yes | 11 | 53.9 |
| interface_shutdown-R3-Gi2 | yes | yes | yes | 29 | 88.4 |
| interface_shutdown-R1-Gi3 | yes | yes | yes | 23 | 76.1 |
