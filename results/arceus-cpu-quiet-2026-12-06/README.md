# ArceusCPU depth-2 rate on a quieter machine (#145)

Re-measures the first target of #145: depth 2 finishes on at least 90% of decisions inside the 400 ms budget. The run on 2026-12-05 (`results/arceus-cpu-vs-arceus-2026-12-05/`) got 44.2% under load from other sessions (median 19, peak 54), so it could not settle this.

Branch `arceus-cpu-speed` at `f314415`, the same command and seed as `results/arceus-cpu-depth2-2026-12-04/`:

```bash
LANGFUSE_HOST= ARCEUS_DECISION_LOG=results/arceus-cpu-quiet-2026-12-06/decisions.log \
  python -m arena.run --challenger v2-pokechamp-cpu --benchmark v1-search --engine local --workers 1 \
  --timeout 0.5 --matches 300 --seed 2 --results-jsonl results/arceus-cpu-quiet-2026-12-06/ab.jsonl
```

Machine: Apple M5 (10 cores), 24 GB. Load average 2.1 at the start and 4.3 at the end. In 45 one-minute samples (`load-samples.txt`) the median was 4.3. It peaked at 20 for about 4 minutes around 15:38, when a test run started in another checkout. An LLM eval (#159, Codex CLI) ran alongside for the last third. The run took 75 minutes.

## Result

| | 2026-12-04 (load 2.7 to 6.1) | this run |
|---|---|---|
| Depth 2 finished | 90.9% (8,345 of 9,178) | **92.1%** (8,447 of 9,167) |
| Depth 1 answer | | 7.2% (658) |
| Partial depth 1 | | 0.7% (62) |
| Agent time median / p90 / p99 / max | | 215 / 369 / 413 / 452 ms |
| Timeouts | 0 | 4, in 4 battles, no forfeits |
| Mewtwo fast-sim fallbacks | 0 | 12 |
| Wins vs Mewtwo | | 145 of 300 (48.3%), Wilson 95% 42.7% to 54.0% |

The first target is met: depth 2 finished on 92.1% of decisions.

The 4 timeouts came in battles 254 to 284, while the LLM eval was running. Each was 508 to 510 ms by the harness clock, while the agent's own clock never passed 452 ms, so the extra time was spent outside the search, waiting for the CPU. The hard deadline (#166) kept each to one random move.

The win rate is within noise of 50% (p = 0.56) and of the 10 s Arceus against Mewtwo (52% to 54% in earlier runs). The side-by-side comparison with the 10 s Arceus is in `results/arceus-cpu-vs-arceus-2026-12-05/` (53.3% against 52.3%, p = 0.81).

`report.py` from `results/arceus-cpu-depth2-2026-12-04/` produced the numbers: `python results/arceus-cpu-depth2-2026-12-04/report.py ab.jsonl decisions.log`.
