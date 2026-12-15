# Search budget: does Arceus gain from more search? (#198)

`ArceusBudget` (`agents/arceus_budget/agent.py`) is Arceus with its search counts set from the environment. Four arms played Mewtwo on the same 500 seeds, one after another: `--engine local --seed 198500 --timeout 10 --workers 2` (`run.sh`). The run went from 2026-12-15 08:03Z to 20:40Z (`times.txt`).

The bar, set before the run: an arm beats base by at least 3 points with McNemar p<0.05 after Holm correction over the three arms.

| arm | sims per pair (turn 1 / turn 2) | deepened (ours / replies) | wins v Mewtwo (Wilson 95%) | mean / max decision |
|---|---|---|---|---|
| base (Arceus) | 8 / 2 | 2 / 2 | 259/500, 51.8% (47.4–56.1) | 275 ms / 1.0 s |
| samples2x | 16 / 4 | 2 / 2 | 253/500, 50.6% (46.2–55.0) | 811 ms / 2.5 s |
| wide | 8 / 2 | 4 / 3 | 279/500, 55.8% (51.4–60.1) | 578 ms / 1.7 s |
| samples4x | 32 / 8 | 2 / 2 | 239/500, 47.8% (43.5–52.2) | 2.8 s / 14.0 s |

Paired against base:

| arm | gap (95%) | discordant | McNemar p | clean subset |
|---|---|---|---|---|
| samples2x | −1.2 (−6.8 to +4.4) | 99 / 105 | 0.73 | n=474, −0.4, p=0.94 |
| wide | +4.0 (−1.6 to +9.6) | 113 / 93 | 0.19 | n=477, +4.0, p=0.20 |
| samples4x | −4.0 (−9.5 to +1.5) | 89 / 109 | 0.18 | n=425, −0.2, p=1.0 |

"Clean" drops battles where either side fell back, timed out or never decided.

Fallbacks per seat (decisions / battles):

| arm | ArceusBudget | Mewtwo |
|---|---|---|
| base | 0 | 17 / 16 (no_known_opponent) |
| samples2x | 0 | 14 / 13 |
| wide | 0 | 9 / 8 |
| samples4x | 0 | 117 / 53 (37 too_slow, 16 no_known_opponent) |

samples4x broke down near the end of its run. After about its 420th battle, decisions began missing the 10 s clock: 84 timeouts in 23 battles, each followed by a random move. 59 battles were never decided and count as losses. Mewtwo also fell back for being too slow. Its full-run figure is therefore not a fair measure of 4× sims. On its clean subset it is level with base (−0.2 points).

The 1-minute load averaged about 7 on 10 cores for the whole run (`loadavg.txt`), more than 2 workers produce: other jobs shared the CPU.

## Verdict

**Fail.** No arm clears the bar. The smallest p is 0.18, before correction. More sims per pair do nothing (−1.2 points at 2×, −0.2 on the clean 4× subset). Deepening more actions and replies is the only change that leans positive, +4.0 points, but 500 battles can't tell it from noise. By the rule set before the run, the next track is the evaluation function, not a faster simulator.
