# J11 performance verification

## Controlled comparison in milliseconds

Run uv run --no-sync python docs/implementation/phase_J/benchmark_replay.py from the project root with the accepted H final archive present. A is archived H. B overlays current application Python files on that same tree. Each process uses the identical archived benchmark prefix with the offline guard, fake model and providers, fixed hash seed and no database fixture. Order AB BA BA AB. Two warmups and 20 measurements per process per workload. Pool 80 samples per side. Median and nearest-rank p95 below. Raw blocks in benchmark.json.

| Operation | H median | J median | H p95 | J p95 |
| --- | ---: | ---: | ---: | ---: |
| Planner | 7.043 | 7.097 | 7.696 | 7.663 |
| Validation | 0.0285 | 0.026 | 0.066 | 0.063 |
| Schedule | 0.0195 | 0.017 | 0.070 | 0.044 |
| Response | 5.548 | 5.7815 | 5.918 | 6.086 |
| Graph | 53.203 | 53.1985 | 64.250 | 71.408 |
| Two simultaneous requests | 62.8405 | 64.2645 | 68.400 | 71.383 |

Graph median was stable. Tail latency increased about 11.1% for the graph and 4.4% for two requests. Paired median increased about 2.3%. Retain this as a regression risk. This single-machine sample cannot distinguish runtime noise from code overhead or predict live latency.

Separately run uv run --no-sync pytest tests/regression/benchmark_phase_j.py -q. One synthetic three-day city, three stays, six visits and directed edges with no network. Two warmups and 20 timed plan builds. Median 0.7726 ms and p95 0.8918 ms in optimization.json. Excludes provider time, budget reconciliation, persistence and UI.
