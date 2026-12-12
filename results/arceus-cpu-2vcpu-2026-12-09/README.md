# ArceusCPU under a 2 vCPU cap (#145)

The last open item of #145: does depth 2 still finish on at least 90% of decisions inside the 400 ms budget when the agent has the CPU League's 2 vCPU? Earlier runs used all 10 cores of an Apple M5.

## The cap

Docker Desktop is not installed, so the runs use Colima (`colima start --cpu 2 --memory 6 --vm-type vz`) and the container runs with `--cpus=2`. The Linux VM has exactly 2 virtual CPUs, so Arceus, its 2 Node simulator workers, the local Showdown runner and everything else in the container share 2 vCPU. Image: `python:3.12-slim-bookworm`, Node 22.12 (linux-arm64), `poke-env`, `numpy`, `tabulate`. The repo and the `.showdown` checkout are bind-mounted.

How faithful it is:

- It enforces the number of cores. It does not enforce the 4 GB RAM limit (the VM has 6 GB).
- The vCPUs are Apple M5 cores under the macOS Virtualization framework, not cloud vCPUs. Per-core speed is probably higher than on a typical 2 vCPU cloud instance, so a real one may be slower. I did not measure one.
- The Mac was not idle. Its load average was 3 to 4.7 during both runs (the VM accounts for about 2 of that, the rest is other sessions), so the VM's vCPUs may have competed with other host processes. Samples are in `load-samples.txt` and `vs-alakazam/load-samples.txt`; `vm:` is the VM's own load average. The sampler for the Mewtwo run stopped at 14:36, when the laptop was paused, after the battles had finished.

Both runs use the command of `results/arceus-cpu-quiet-2026-12-06/` (`v2-pokechamp-cpu`, local runner, `--workers 1`, `--timeout 0.5`, `--seed 2`, 300 battles), inside the container. Only the benchmark differs. `report.py` from `results/arceus-cpu-depth2-2026-12-04/` produced the numbers.

## Result

| | 10 cores, Mewtwo (12-06) | 2 vCPU, Mewtwo | 2 vCPU, Alakazam |
|---|---|---|---|
| Depth 2 finished | 92.1% | **57.3%** (5,322 of 9,284) | **93.3%** (7,154 of 7,664) |
| Depth 1 answer | 7.2% | 38.8% | 6.6% |
| Partial depth 1 | 0.7% | 3.7% | 0.1% |
| Agent time median / p90 / p99 / max | 215 / 369 / 413 / 452 ms | 372 / 407 / 430 / 489 ms | 229 / 375 / 410 / 503 ms |
| Decisions over 400 ms / over 500 ms | | 4,065 / 0 | 552 / 1 |
| Timeouts | 4 | 0 | 2, in 2 battles, no forfeits |
| Mewtwo fast-sim fallbacks | 12 | 78 | n/a |
| Wins | 145 of 300 (48.3%) | 156 of 300 (52.0%), Wilson 46.4% to 57.6% | 239 of 300 (79.7%), Wilson 74.8% to 83.8% |

## What it means

The two 2 vCPU runs differ in who else uses the 2 vCPU.

- Against Alakazam, which takes almost no CPU, Arceus has the 2 vCPU to itself and depth 2 finishes on 93.3% of decisions. That meets the 90% target. This run matches the CPU League's rule, which caps the challenger's compute and says nothing of the opponent's.
- Against Mewtwo, which runs in the same container and searches for 250 ms of its own Node time every decision, Arceus gets about half the CPU and depth 2 drops to 57.3%. The 78 fast-sim fallbacks show Mewtwo was starved too. This is harsher than the league's setup (both bots on one 2 vCPU box), which is why I added the Alakazam run.
- No code change was needed. The hard deadline from #166 held in both runs: no battle was forfeited and every miss cost one random move. The two Alakazam timeouts were 502.9 and 500.4 ms by the harness clock.
- Against Mewtwo with half the CPU, the win rate (52.0%) is within noise of the 10-core runs (48% to 53%). The Alakazam win rate is a sanity check, not a rating.

I did not profile the remaining 6.7% of depth-1 answers in the Alakazam run.
