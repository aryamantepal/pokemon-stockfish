# Playouts at Arceus's second-turn leaves (#140)

**Result: fails the bar.** ArceusRollout won 245 of 500 against Mewtwo and plain Arceus won 253 of 500 on the same battle seeds: -1.6 points, 95% interval -7.3 to +4.1, McNemar p = 0.63. The bar, set before the run, was a paired gain of at least 3 points with p < 0.05. The 245 includes 31 replayed battles (see below). As first run it was 235 of 500, which also fails.

ArceusRollout is Arceus with one change. At the second turn of its search it plays out the leaves that decide each position's value: 4 more turns on Showdown's simulator, 2 playouts a leaf, with HeuristicBot choosing for both sides. A leaf is worth 25% its static score and 75% the playouts' mean.

## Numbers

Mewtwo is `v1-search`. Both arms: `--engine local --seed 216600 --timeout 10`, 500 battles.

| | Rollout, with replays | Rollout, as run | Arceus (shared control) |
|---|---|---|---|
| Wins | 245 / 500 (49.0%) | 235 / 500 (47.0%) | 253 / 500 (50.6%) |
| Wilson 95% | 44.6% to 53.4% | 42.7% to 51.4% | 46.2% to 55.0% |
| Arceus-side fallbacks | 0 | 0 | 0 |
| Arceus-side timeouts | 27 in 12 battles | 27 in 12 battles | 0 |
| Forfeits after 3 timeouts in a row | 7 | 7 | 0 |
| Forfeits without a move | 0 | 31 | 0 |
| Arceus-side exceptions | 0 | 0 | 0 |
| Mewtwo fallbacks | 228 decisions in 73 battles | 257 in 102 | 341 in 121 |
| Decision latency, mean of battle means / worst | 1,173 ms / 10,052 ms | 1,105 ms / 10,052 ms | 750 ms / 4,367 ms |

| Paired by battle | Battles | Rollout minus Arceus | 95% interval | Won only by rollout / only by Arceus | McNemar p |
|---|---|---|---|---|---|
| **With replays (verdict)** | 500 | -1.6 points | -7.3 to +4.1 | 100 / 108 | 0.63 |
| With replays, no Mewtwo fallback in either arm | 329 | -3.3 points | -10.1 to +3.4 | 59 / 70 | 0.38 |
| As run | 500 | -3.6 points | -9.2 to +2.0 | 94 / 112 | 0.24 |
| As run, no Mewtwo fallback in either arm | 309 | -3.6 points | -10.5 to +3.4 | 55 / 66 | 0.36 |

Peak 1-minute load, on 10 cores: 91.7 in the rollout arm's first 120 battles, 77.0 in the rest, 96.2 in the control.

## How the run went

- Battles 1 to 120 ran on 2 workers at a mean load of 54, then the arm was paused.
- It resumed at battle 121 on 2 workers at 23:47 UTC on 16 December. Load went above 8 at about 23:52 and peaked at 77. I don't know the cause. At 23:57 it had been above 8 for 5 minutes, so the two current battles finished and the run continued on 1 worker from battle 177. It stayed on 1 worker to the end.
- During that spike ArceusRollout missed its 10 s clock. Its process was still busy when the next battles began, so it forfeited 31 battles between 137 and 169 without making a move. The control won 13 of those 31.
- The maintainer approved replaying those 31 on the same seeds, and using the replays for the verdict, after seeing the partial score. They were picked by one rule, that the agent never moved. ArceusRollout won 10 of the 31 replays. The original records are kept.
- The battles with timeouts stand as played, because being slow is a real cost of playouts. Seven were lost on the clock. Winning all seven would still give only 252, one short of the control.
- The driver was replaced at battle 218 by one that restarts the agents after a missed clock. Battle 218 had no result yet and was played again. There were no timeouts after that.

## What it doesn't settle

The arms ran under different load. The control ran at a mean load of 50, and most of the rollout arm at about 5, so Mewtwo fell back to its weaker fast sim in more control battles (121 against 73). That favours the control. Dropping those battles doesn't help the rollout arm (-3.3 points), but that subset is smaller and its interval is wide. The run can't rule out a small gain or a small loss.

## Files

- `agents/arceus_rollout/agent.py`, `tests/test_arceus_rollout.py`: the agent and its tests. The shared search gains an optional hook, `Roles.refine`, which is unset for every other agent. Battles ran before a final commit that only added type annotations to the agent.
- `run.sh` (battles 1 to 120), `resume.py` (121 to 217), `finish.py` (218 to 500 and the replays).
- `treatment-part1.jsonl`, `treatment-part2.jsonl`: every battle as first run. `treatment-replay.jsonl`: the 31 replays, listed in `replay-battles.txt`.
- `treatment-as-run.jsonl`, `treatment-with-replays.jsonl`, `control.jsonl`: the files compared. `summarize.py` writes `summary-as-run.json` and `summary-with-replays.json`.
- `events-part2.txt`: when the worker count and the driver changed. `schedule-part2.jsonl`: each battle's start, end and worker count. `loadavg.txt`, `loadavg-part2.txt`, `control-loadavg.txt`: load, once a minute.
- `offline.py`: a script to check how well playouts predict the winner. No result from it is recorded here.
