# NetOps Copilot eval: 2026-12-22 01:02

Model `gemini-3.5-flash-lite` (gemini), effort `medium`, 30 scenarios scored.

| Metric | Value |
|---|---|
| Root-cause accuracy | 100.0% |
| Exact fault location | 100.0% |
| Proposed fix verified working | 96.7% |
| Changes that passed safety checks | 96.7% |
| Extra (wrong) findings | 0 |
| Runs with errors | 0 |
| Avg tool calls per incident | 21.3 |
| Median / p90 time to diagnosis | 89.8 s / 126.7 s |
| Avg cost per incident | $0.0 |

## Per scenario

| Scenario | Root cause | Location | Fix works | Tools | Time (s) |
|---|---|---|---|---|---|
| interface_shutdown-R2-Gi1 | yes | yes | yes | 11 | 54.6 |
| interface_shutdown-R3-Gi2 | yes | yes | yes | 20 | 78.9 |
| interface_shutdown-R1-Gi3 | yes | yes | yes | 28 | 102.4 |
| ip_subnet_mismatch-R2-Gi1 | yes | yes | yes | 23 | 71.6 |
| ip_subnet_mismatch-R3-Gi2 | yes | yes | yes | 25 | 116.3 |
| ip_subnet_mismatch-R1-Gi3 | yes | yes | yes | 19 | 99.7 |
| area_mismatch-R2-Gi1 | yes | yes | yes | 20 | 88.9 |
| area_mismatch-R3-Gi2 | yes | yes | yes | 23 | 92.7 |
| area_mismatch-R1-Gi3 | yes | yes | yes | 23 | 81.3 |
| timer_mismatch-R2-Gi1 | yes | yes | yes | 15 | 70.6 |
| timer_mismatch-R3-Gi2 | yes | yes | yes | 17 | 73.0 |
| timer_mismatch-R1-Gi3 | yes | yes | yes | 23 | 102.5 |
| mtu_mismatch-R2-Gi1 | yes | yes | **no** | 13 | 55.8 |
| mtu_mismatch-R3-Gi2 | yes | yes | yes | 16 | 57.5 |
| mtu_mismatch-R1-Gi3 | yes | yes | yes | 14 | 54.9 |
| acl_blocks_ospf-R2-Gi1 | yes | yes | yes | 22 | 90.7 |
| acl_blocks_ospf-R3-Gi2 | yes | yes | yes | 12 | 65.9 |
| acl_blocks_ospf-R1-Gi3 | yes | yes | yes | 30 | 99.3 |
| auth_mismatch-R2-Gi1 | yes | yes | yes | 17 | 81.4 |
| auth_mismatch-R3-Gi2 | yes | yes | yes | 17 | 126.7 |
| auth_mismatch-R1-Gi3 | yes | yes | yes | 21 | 79.3 |
| passive_interface-R2-Gi1 | yes | yes | yes | 21 | 65.1 |
| passive_interface-R3-Gi2 | yes | yes | yes | 25 | 79.1 |
| passive_interface-R1-Gi3 | yes | yes | yes | 16 | 126.3 |
| physical_errors-R2-Gi1 | yes | yes | yes | 40 | 123.6 |
| physical_errors-R3-Gi2 | yes | yes | yes | 15 | 110.6 |
| physical_errors-R1-Gi3 | yes | yes | yes | 29 | 113.7 |
| multi-1 | yes | yes | yes | 30 | 307.5 |
| multi-2 | yes | yes | yes | 26 | 452.5 |
| multi-3 | yes | yes | yes | 28 | 294.2 |
