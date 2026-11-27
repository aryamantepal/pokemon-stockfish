# Arceus against Mewtwo on current main (2026-11-26, $0)

## Prediction (written before any battle was played)

Arceus wins 50–58%: no measured change from 712/1,310 (54%). #151 changes how both bots fill in an opponent's hidden set, and #146 only makes the simulator faster, so neither should move the gap much.

## Setup

- **Command:** `results/arceus-mewtwo-2026-11-26/run.sh 300` (`arena.run --challenger v2-pokechamp --benchmark v1-search --engine local --workers 2 --matches 300 --timeout 60`, `ARCEUS_SIM_WORKERS=1`)
- **Commit:** main at 4917a84 plus the local runner as first written (fast-runner at 9bd60ce, before the review fixes in [#152](https://github.com/aryamantepal/pokemon-stockfish/pull/152)). The runner does not change either agent. Its seeds then left half of each battle's PRNG state fixed; teams were all different and the fidelity check matched the server path, so no effect is expected.
- **Same as the 54% runs:** `gen9randombattle`, 60 s clock, Arceus's fixed search (depth 2, top 2 actions and replies, 8 sims then 2, λ = 1.0), Mewtwo's own 250 ms search budget, one Node simulator process for Arceus.
- **Different:** the local runner instead of a Showdown server (fidelity in `../fast-runner-2026-11-26/`), and the code after #146 and #151.
- **Load:** 2 battles at a time here and 1 from another session's runs against Arceus, 3 in all, as the depth-k stages ran three configs side by side. Also running: macOS `BTLEServer` at about one core, an Ollama server for another project.
- **Machine:** Apple M5 (4 performance and 6 efficiency cores), 24 GB, macOS 26.5.2.
- **Started:** 2026-11-26 22:22 EST

## Results

Finished at 23:25, 63 minutes for 300 battles.

| | battles | Arceus wins | win rate (Wilson 95%) | turns | Arceus mean / max decision | Mewtwo fast-sim fallbacks | timeouts, random moves, exceptions, unplayed |
|---|---|---|---|---|---|---|---|
| this run | 300 | 160 | 53.3% (47.7–58.9%) | 30.8 | 674 / 2,907 ms | 71, all in the last 4 battles | none |
| the earlier runs, pooled | 1,310 | 712 | 54.4% (51.6–57.0%) | | 0.8 / 2.9 s | | |

- **No measured change.** This run against the pooled 712/1,310: −1.0 points, Newcombe 95% interval −7.3 to +5.2 points, z = −0.32, p = 0.75. The prediction (50–58%) held.
- **Arceus is still ahead of Mewtwo, by about as much as before,** but this run alone cannot show it: its interval reaches down to 47.7%. Pooled with the earlier runs, 872/1,610 (54.2%, 51.7–56.6%).
- **Mewtwo played its own search throughout,** apart from the last 4 battles to finish. In those it fell back to the fast sim in 71 decisions ("too slow", 1 to 35 a battle), while the machine was busy with macOS XProtect and syspolicyd scans, VS Code and other apps. Arceus won 3 of those 4. Without them: 157/296 (53.0%).
- **Arceus took 674 ms a decision on average** (the mean of each battle's mean), against about 0.8 s before #146, with one Node simulator process and three battles sharing the machine.
- **Sides:** Arceus won 82 of its 150 battles as p1 and 78 of 150 as p2.

Raw results: `arceus-vs-mewtwo.jsonl` (one line per battle, in the order they finished) and `arceus-vs-mewtwo.out`.
