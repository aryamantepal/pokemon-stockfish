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
