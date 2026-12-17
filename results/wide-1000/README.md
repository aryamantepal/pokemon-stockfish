# Wide depth-2 search on 1,000 fresh seeds (#198)

#215 found one setting that leaned positive: deepen 4 of our actions against 3 replies each, instead of Arceus's 2 and 2. It measured +4.0 points (p=0.19) on 500 seeds. This retests it on 1,000 new seeds.

`ArceusBudget` (`agents/arceus_budget/agent.py`, on the `wide-1000` branch, not on main) ran two arms against Mewtwo on the same 1,000 seeds, one after the other: `--engine local --seed 215000 --timeout 10 --workers 2` (`run.sh`; #215 used seed 198500). The wide arm ran 2026-12-15 20:54Z to 2026-12-16 00:06Z, then the control ran to 01:46Z (`times.txt`).

The bar, set before the run: wide beats the control by at least 3 points with McNemar p<0.05. This is a single pre-registered comparison, so no correction is applied.

| arm | sims per pair (turn 1 / turn 2) | deepened (ours / replies) | wins v Mewtwo (Wilson 95%) | mean / max decision |
|---|---|---|---|---|
| wide | 8 / 2 | 4 / 3 | 542/1000, 54.2% (51.1–57.3) | 670 ms / 3.1 s |
| control (Arceus) | 8 / 2 | 2 / 2 | 494/1000, 49.4% (46.3–52.5) | 316 ms / 2.7 s |

Paired:

| | gap (95%) | discordant (wide only / control only) | McNemar p |
|---|---|---|---|
| all 1,000 | +4.8 (+0.9 to +8.7) | 227 / 179 | 0.020 |
| clean subset, n=918 | +4.4 | 207 / 167 | 0.044 |

"Clean" drops battles where either side fell back, timed out or never decided.

Fallbacks per seat (decisions / battles):

| arm | ArceusBudget | Mewtwo |
|---|---|---|
| wide | 0 | 53 / 48 (50 no_known_opponent, 3 too_slow) |
| control | 0 | 63 / 40 (32 no_known_opponent, 31 too_slow) |

Neither arm had timeouts, random moves, agent exceptions, undecided battles or draws.

The 1-minute load averaged 9.1 on 10 cores (most 35.5), well above what 2 workers produce: other jobs shared the CPU (`loadavg.txt`). Mewtwo's too_slow fallbacks come from that load, and there were more of them in the control arm.

## Verdict

**Pass.** Wide beats Arceus's own setting by +4.8 points with p=0.020 on 1,000 paired battles. The clean subset agrees (+4.4, p=0.044). Together with #215 (+4.0 on 500 other seeds) that makes 1,500 seeds pointing the same way. Wide doubles the mean decision time to 670 ms, still well inside the hosted Arceus's 10 s clock and far over the CPU League's 500 ms.
