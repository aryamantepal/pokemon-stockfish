# Decision probes for the failed-Protect gap (2026-12-04, no battles)

The same positions and engine seeds, decided by main (`cfa3110`) and by `set-sampler-followups` (`aa954f0`).
Positions are 600 seeded gen9 random-battle team pairs: `node teams.js <.showdown dir> 600 1000 > teams.json` (6.8 MB, not kept).

| probe | positions | same choice | notes |
|---|---|---|---|
| Arceus, own active has a Protect-like move, streak 1 (`probe.py ... 1`, `*-c1.jsonl`) | 273 | 273 | second Protect picked on the same 23 positions in both |
| Arceus, opponent's active has terastallized (`probe2.py ... arceus`, `*-teraopp.jsonl`) | 240 | 233 | switches 60 / 63, Protect 3 / 2 |
| Mewtwo, opponent's active has terastallized, 16 rounds always (`probe2.py ... mewtwo`, `*-mewtwo.jsonl`) | 240 | 236 | switches 44 / 46, Protect 3 / 3 |

`check_streak.py`: on the branch, Protect succeeds 1.0 / 0.33 / 0.07 of the time at streaks 0 / 1 / 2 when the opponent's view holds a whole sampled set (nothing drawn), and 1.0 / 0.30 / 0.11 when step draws.
`mutate.py`: the regression test from `42bbd3a` fails when `opponent_view` or the sim request drops the streak.
Run each script with the checkout's venv from this folder, giving the checkout path as the first argument (`check_streak.py` and `mutate.py` run from the checkout root).
