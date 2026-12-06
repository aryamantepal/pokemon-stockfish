# ArceusCPU under the 500 ms clock against Arceus on a 10 s clock (2026-12-05, $0)

Part of #145, second "done when": ArceusCPU (`v2-pokechamp-cpu`, 400 ms budget, `--timeout 0.5`) should match its full-depth self (`v2-pokechamp`, Arceus, `--timeout 10`) within noise. Branch `arceus-cpu-speed` at `47034c8`.

## Result

300 battles each against Mewtwo (`v1-search`), both arms started together and running side by side, `--engine local --workers 1 --seed 2`.

| | ArceusCPU, 0.5 s clock | Arceus, 10 s clock |
|---|---|---|
| Wins | 160 (53.3%) | 157 (52.3%) |
| Wilson 95% | 47.7% to 58.9% | 46.7% to 57.9% |
| Timeouts / random moves / forfeits | 0 / 0 / 0 | 0 / 0 / 0 |
| Agent exceptions, unplayed battles | 0, 0 | 0, 0 |
| Mewtwo fast-sim fallbacks | 249 | 19 |
| Slowest decision by the harness clock | 473 ms | 2,066 ms (slowest battle max) |
| Decision time | median 401.5 / p90 407.4 / p99 419.8 / max 453.5 ms (agent clock, 9,538 decisions) | mean of battle means 420 ms; median battle max 746 ms, p90 1,151 ms (no per-decision log) |

- Difference, ArceusCPU minus Arceus: +1.0 point, z = 0.25, p = 0.81. No measured difference. Each arm alone is also within noise of 50% (ArceusCPU p = 0.25).
- Depth 2 finished on only **44.2%** of ArceusCPU's decisions (4,220 of 9,538). 52.8% played the depth-1 answer, 3.0% a partial depth 1, and 1 decision HeuristicBot. That misses #145's 90% target in this run. See Load.

## Load (this is not a quiet-machine measurement)

Apple M5, 10 cores. Load average was 2.7 at the start (15:23) and 11.5 at the end (16:38). Sampled every minute (`load-samples.txt`, 73 samples), the 1-minute load had a median of 19.3 and a peak of 53.8. It came from other agents' battles and from my own test-suite run early on, which pushed load to 13 and higher. Nothing here controls for that.

The load slowed ArceusCPU's simulator calls, so fewer depth-2 searches fit in 400 ms. It also starved Mewtwo, which fell back to the fast sim 249 times against ArceusCPU (19 against Arceus). The 10 s arm isn't clocked tightly, so the load cost only the CPU arm depth. That makes the win-rate comparison conservative for ArceusCPU, but the matching win rate also reflects a weakened Mewtwo, so it isn't strength against a healthy one.

The hard deadline held: 0 timeouts and 0 forfeits at load up to 54. The slowest decision took 473 ms by the harness clock and 453.5 ms by the agent's own, inside the 500 ms clock.

For the depth-2 rate, the quieter run of 2026-12-04 stands: 90.9% (8,345 of 9,178) at load 2.7 to 6.1 (`results/arceus-cpu-depth2-2026-12-04/`). I found no further clear speedup to push it higher. Profiling there put about 2.5 ms per decision outside the search, so what remains is simulator calls, and nothing measured here showed a win there. I couldn't re-measure at low load on a shared machine.

## Run

```bash
LANGFUSE_HOST= ARCEUS_DECISION_LOG=results/arceus-cpu-vs-arceus-2026-12-05/cpu-decisions.log \
  python -m arena.run --challenger v2-pokechamp-cpu --benchmark v1-search --engine local --workers 1 \
  --timeout 0.5 --matches 300 --seed 2 --results-jsonl results/arceus-cpu-vs-arceus-2026-12-05/cpu.jsonl
LANGFUSE_HOST= python -m arena.run --challenger v2-pokechamp --benchmark v1-search --engine local --workers 1 \
  --timeout 10 --matches 300 --seed 2 --results-jsonl results/arceus-cpu-vs-arceus-2026-12-05/full.jsonl
```

Both ran at the same time. I started two `arena.run` processes instead of `arena.ab` because `arena.ab` takes one `--timeout` for every arm (these need 0.5 s and 10 s) and always plays a screening tier first. Only ArceusCPU writes `ARCEUS_DECISION_LOG`, so the 10 s arm has no per-decision log and no `full-decisions.log` exists.

## What it says

- Under the 500 ms clock ArceusCPU can't be told from Arceus on 10 s: 53.3% against 52.3%, p = 0.81, with 0 timeouts. 300 battles each can't separate differences under about 11 points.
- Depth 2 finished far less often than 90% under this heavy load. Whether the CPU League's host reaches 90% is still untested.

## Files

`cpu.jsonl`, `cpu-decisions.log`, `cpu.out`, `full.jsonl`, `full.out`, `load-start.txt`, `load-end.txt`, `load-samples.txt`, `report.py` (`python report.py cpu.jsonl cpu-decisions.log`).
