# Monotone evaluation A/B (2026-11-30, $0)

## Prediction (written before any battle was played)

The change touches two corners of `SearchBot.evaluate_state`: a Pokémon at -5 or -6 in all four of attack, defence, Sp. Def and speed (the drop is now floored at -1 of a Pokémon), and a target of a raised attack (it is now charged at every HP up to the highest one the boost newly KOs, not only in between). Neither is common. In the 16 sampled real positions the evaluation itself did not move (`evaluate_state` golden unchanged); only rollout leaves moved, by 0.02 to 0.36, and no chosen action changed in `searchbot_showdown`.

- **Mewtwo vs Alakazam (300 each):** new minus old within 4 points of 0. Not significant (p > 0.05). Both arms near 78% on a quiet machine.
- **Arceus vs Mewtwo with the old evaluation (300 each, 10 s clock):** new minus old within 5 points of 0, not significant. Both near 54 to 57%.
- **Arceus vs SetupSweeper (200 each):** new minus old between -3 and +5 points, not significant. The sweeper gain from #158 (+8.5 over no sweep term) should survive: both arms near 80%. The new term charges low-HP targets of a boosted attacker too, so if anything it prices a sweep slightly more.
- **Engine steps per decision:** within 5% between arms. `_sweep_value` makes the same damage calls per target as before (two), and only runs while some Pokémon has a raised attack.
- **Chance I am wrong:** about 1 in 10 per pair that a pair shows a significant difference at p < 0.05 with no real effect, since there are three pairs. The bar to ship is no significant regression in any pair.

Machine load is the main risk. At 30 to 90 load average Mewtwo (500 ms clock) falls back to the fast sim on many decisions and Arceus decisions approach the 10 s clock. Arms run side by side so load hits both, but it adds variance, so each arm's fallbacks, timeouts, steps per decision and the load average are recorded below.

## Arms

`mewtwo_new.py`, `mewtwo_old.py`, `arceus_new.py`, `arceus_old.py` set `monotone_eval` True or False and count engine steps per decision (`counting.py`, one JSON line each in `steps-*.jsonl`). `mewtwo_bench.py` is Mewtwo with the old evaluation, the fixed opponent for the Arceus runs. Opponents: `v0-heuristic` (Alakazam), `agents/setup_sweeper/agent.py`.

## Results

All free: Showdown's simulator in-process (`--engine local`), no network or API calls. Each arm is the challenger, so wins are the arm's wins. `python results/eval-monotone-2026-11-30/analyse.py <pair-dir>` prints these tables.

| Pair | new | old | new minus old (Newcombe 95%) | p |
|---|---|---|---|---|
| Mewtwo vs Alakazam, 500 ms | 164/300, 54.7% (49.0% to 60.2%) | 161/300, 53.7% (48.0% to 59.2%) | +1.0 (-6.9 to +8.9) | 0.81 |
| Arceus vs Mewtwo (old evaluation), 10 s | 157/300, 52.3% (46.7% to 57.9%) | 164/300, 54.7% (49.0% to 60.2%) | -2.3 (-10.2 to +5.6) | 0.57 |
| Arceus vs SetupSweeper, 10 s | 165/200, 82.5% (76.6% to 87.1%) | 155/200, 77.5% (71.2% to 82.7%) | +5.0 (-2.9 to +12.8) | 0.21 |

| Pair | arm | timeouts | own fast-sim fallbacks / decisions | median (mean) engine steps per decision | load average |
|---|---|---|---|---|---|
| Mewtwo vs Alakazam | new | 3 | 7,390 / 7,506 | 384 (409) | 32 to 51, mean 44 |
| | old | 6 | 7,307 / 7,624 | 384 (392) | |
| Arceus vs Mewtwo | new | 0 | 0 / 9,245 | 920 (922) | 6 to 31, mean 11 |
| | old | 0 | 0 / 9,764 | 952 (925) | |
| Arceus vs SetupSweeper | new | 0 | 0 / 4,472 | 672 (678) | 6 to 9, mean 8 |
| | old | 0 | 0 / 4,549 | 672 (689) | |

No battle went unplayed and no agent raised. The fixed Mewtwo opponent in the Arceus pair fell back to the fast sim on 185 (new arm's battles) and 136 (old arm's battles) of its decisions.

**The Mewtwo pair is mostly fast-sim Mewtwo.** It ran at load 32 to 51, and 96% to 98% of Mewtwo's decisions found Showdown's lookahead too slow for the 500 ms clock and used the fast sim. That is why both arms sit near 54% rather than the 78% Mewtwo gets on a quiet machine (57% is the fast-sim figure in `AGENTS.md`). The fast sim scores leaves with the same `evaluate_state`, so the pair still tests the change, but on the fast-sim lookahead and not the one hosted Mewtwo plays on a quiet machine. The two Arceus pairs ran at load 6 to 31 with no fallbacks on Arceus's side.

The Arceus vs Mewtwo pair was restarted from zero at 14:22 after a pause at 12 and 13 battles (load 44). The 300 battles here are all from the restart.

## Prediction against the outcome

- Mewtwo vs Alakazam: within 4 points of 0 and not significant, as predicted. Not near 78%: see the load note above.
- Arceus vs Mewtwo: within 5 points of 0, not significant, both near 54% to 57% (52.3% and 54.7%), as predicted.
- Arceus vs SetupSweeper: +5.0, at the top edge of the predicted -3 to +5, not significant, both near 80%, as predicted. The #158 sweeper gain holds in both arms.
- Engine steps per decision: medians within 4% in every pair, means within 5%, as predicted.

## Verdict

Ship. No pair shows a significant difference in either direction, so the bar (no significant regression in any pair) is met. These runs cannot tell the new evaluation from the old in strength. Each interval is about 8 points wide on either side. The case for the change is that the evaluation is now monotone in HP, which the Z3 and Hypothesis tests prove and check. Nothing here says it costs strength.

## Files

Per pair folder: `new.jsonl` and `old.jsonl` (one line per battle), `new.out` and `old.out` (the runner's log), `steps-new.jsonl` and `steps-old.jsonl` (engine steps per decision), `load.log` (load average once a minute). `run_all.sh` runs the pairs (the finished Mewtwo pair is commented out after the restart), and `run_pair.sh` runs one.
