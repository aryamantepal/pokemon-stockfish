# Arceus and ArceusCPU against the fixed Mewtwo, on a fresh seed (#200)

Neither bot beats Mewtwo. Arceus won 260 of 500 (52.0%) and ArceusCPU won 253 of 500 (50.6%). Both 95% intervals include 50%, as they did in #204.

Each bot played Mewtwo (`v1-search`, with #196's timing fix) on the same 500 battles, one arm after the other: main at 8d248d3, `--engine local --workers 2 --seed 200500 --timeout 10` (`run.sh`). The rule set before the run: a bot is stronger than Mewtwo if its Wilson 95% lower bound is above 50%.

| arm | all battles (Wilson 95%) | fallback-free battles | mean / max decision |
|---|---|---|---|
| Arceus | 260/500, 52.0% (47.6 to 56.3) | 252/483, 52.2% (47.7 to 56.6) | 326 ms / 3.1 s |
| ArceusCPU | 253/500, 50.6% (46.2 to 55.0) | 248/483, 51.3% (46.9 to 55.8) | 290 ms / 479 ms |

Arceus minus ArceusCPU, paired by battle:

| battles | gap in points (95%) | only Arceus won / only ArceusCPU won | McNemar p |
|---|---|---|---|
| all 500 | +1.4 (−4.0 to +6.8) | 100 / 93 | 0.67 |
| 469 fallback-free in both arms | +0.6 (−5.0 to +6.3) | 92 / 89 | 0.88 |

Fast-sim fallbacks per seat:

| arm | challenger | Mewtwo |
|---|---|---|
| Arceus | 0 | 32 in 17 battles (23 `too_slow`, 9 `no_known_opponent`) |
| ArceusCPU | 0 | 24 in 17 battles (11 `too_slow`, 13 `no_known_opponent`) |

Neither arm had a timeout, random move, exception or unplayed battle. ArceusCPU had the 10 s clock here instead of its usual 500 ms, but no decision took longer than 479 ms. The 1-minute load averaged 9.7 in the Arceus arm and 9.5 in the ArceusCPU arm, on 10 cores (`loadavg.txt`).

## With the other runs since the fix

| runs | Arceus | ArceusCPU |
|---|---|---|
| seed 173000 (#204) | 254/500, 50.8% | 253/500, 50.6% |
| seed 200500 (this run) | 260/500, 52.0% | 253/500, 50.6% |
| both seeds | 514/1,000, 51.4% (48.3 to 54.5) | 506/1,000, 50.6% (47.5 to 53.7) |

Over both seeds the paired gap is +0.8 points (−3.2 to +4.8, McNemar p = 0.73).

`ArceusBudget` at Arceus's own settings has also played Mewtwo twice as a control arm: 259/500 on seed 198500 (#215) and 494/1,000 on seed 215000 (`results/wide-1000`, branch `wide-1000`). With those, Arceus's settings have won 1,267 of 2,500 battles since the fix, 50.7% (48.7 to 52.6). An edge of more than about 3 points over Mewtwo is unlikely.
