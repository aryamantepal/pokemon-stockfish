# ArceusCPU (400 ms budget) against Mewtwo under the 500 ms clock (2026-12-04, $0)

Part of #145. ArceusCPU (`v2-pokechamp-cpu`, `agents/arceus_cpu`) is Arceus's depth-2 search run as an anytime search inside 400 ms: depth 1 first, then depth 2 for the kept pairs until the budget runs out.

Command (main at `cfa3110`, local runner, one battle at a time):

```bash
LANGFUSE_HOST= ARCEUS_DECISION_LOG=results/arceus-cpu-2026-12-04/ab-decisions.log \
  python -m arena.run --challenger v2-pokechamp-cpu --benchmark v1-search --engine local --workers 1 \
  --timeout 0.5 --matches 300 --seed 2 --results-jsonl results/arceus-cpu-2026-12-04/ab.jsonl
```

Machine: Apple M5 (10 cores), 24 GB. Not quiet: load average 4.8 at the start and 5.4 at the end (a game, a dictation app and other sessions; `load-ab.txt`). A 20-battle pilot ran first (`pilot.*`, seed 1).

## Result

| | value |
|---|---|
| Battles | 300 |
| ArceusCPU wins | 140 (46.7%), Wilson 95% 41.1% to 52.3% |
| Against 50% | z = −1.15, p = 0.25 |
| Battles without a timeout | 279, ArceusCPU won 134 (48.0%) |
| Timeouts (random move played) | 36, in 21 battles |
| Forfeits (3 timeouts in a row) | 4 (battles 6, 34, 50, 264) |
| Mewtwo fast-sim fallbacks | 22 |
| Agent exceptions, unplayed battles | 0, 0 |

Decision times from `ab-decisions.log` (search time only, 9,392 decisions):

| | value |
|---|---|
| Depth 2 finished | 67% (#145 asks for at least 90%) |
| Median / p90 / p99 / max | 351 / 418 / 444 / 748 ms |
| Over 500 ms | 19 |

The harness counted 36 timeouts against 19 searches over 500 ms, so about half the timeouts came from time outside the search (harness, websocket view, process scheduling).

## What it says

- Under the 500 ms clock on this machine, ArceusCPU does not beat Mewtwo: 46.7%, and the interval includes 50%. Arceus on a 10 s clock won 54% (712/1,310). The gain comes from depth 2, and at 400 ms depth 2 finishes on only two decisions in three.
- It forfeits: 4 of 300 battles. The 400 ms budget is checked between steps, so one slow simulation call overruns it.
- Don't host it. #145 needs a faster depth 2 (profiling first), and a hard deadline so a slow call can't cost the battle.
- The load was not low, so the timing numbers are an upper bound for this machine. A quiet rerun would only matter after the search gets faster.

## With a hard deadline (branch `arceus-cpu-deadline`, `7a17c21`)

The search runs on its own thread, and at 400 ms the agent plays the best answer it has (depth 2, else depth 1, else a partial depth 1, else HeuristicBot's pick). Same command, 100 battles, same seed (`deadline.*`). Load average 3.0 at the start, lower than the main run.

| | main, first 100 of the run above | deadline branch, 100 |
|---|---|---|
| ArceusCPU wins | 47 | 56 |
| Timeouts / forfeits | 11 in 5 battles / 3 (battles 6, 34, 50) | **0 / 0** |
| Slowest decision (harness) | 532 ms | 448 ms |
| Mewtwo fast-sim fallbacks | 22 | 0 |

Every one of 3,250 decisions answered within 448 ms: 2,313 with depth 2 (71%) and 937 with depth 1. No heuristic or partial answers were needed. The 9-point win difference is not significant at 100 battles, and the lighter load also helped (Mewtwo had no fallbacks), so it is no evidence of a strength change. What the run shows is that the deadline holds.
