# Pricing a stat-boosted sweeper in the search evaluation (2026-11-27, $0)

## Problem

The outside bot ydsouzaBot started winning against every hosted bot after 02:23 UTC with setup moves plus Terastallization. In Arceus's losses its boosted Pokémon took 2.7 KOs a game.

## Diagnosis (confirmed before any change)

`SearchBot.evaluate_state` valued stat stages at `BOOST_VALUE = 0.15` per doubling, so a +2 attacker was worth 0.15 of a Pokémon, where a healthy Pokémon is worth 2. Arceus and Mewtwo look one or two turns ahead and do not see the sweep that follows. `diagnose.py` builds one of our six Pokémon against an opponent at +0, +2 and +4 Attack:

| opponent | total eval | boosts term |
|---|---|---|
| +0 Atk | +9.700 | 0.000 |
| +2 Atk | +9.550 | -0.150 |
| +4 Atk | +9.462 | -0.238 |

Prediction (written before running it): the eval moves by about 0.15. Measured: 0.15. Confirmed.

I did not test whether the bots pick the punishing options (hit the setter, phaze, Haze, switch to a check, tera defensively). The search uses Showdown's simulator, so it can pick them when the eval rewards removing the boost. After the change, the eval prefers a cleared boost by more than 1.0 (`test_evaluation_prefers_the_sweeper_gone_or_its_boosts_cleared`).

## Change

`SearchBot._sweep_value`: for an active Pokémon with a raised Attack or Sp. Atk, count how many Pokémon on the other side it newly KOs in two hits or fewer with its boosts but not without them (expected damage, unrevealed STAB stand-ins included). Each costs that side `SWEEP_VALUE = 0.4`, scaled by the attacker's HP. It sits inside the `boosts` component, so `EVAL_WEIGHTS` and its fit script are unchanged. It applies to both sides. `SearchBot(sweep_value=0.0)` gives the old evaluation, which the A/B uses as control. In the diagnostic position the +2 total drops from +9.55 to +7.15.

## A/B: not conclusive

Command, from `mewtwo-vs-sweeper/README.md`: `python -m arena.ab` with control `mewtwo_old.py` (sweep 0), challenger `v1-search`, opponent `agents/setup_sweeper/agent.py` (a test opponent that sets up when safe, attacks, and teras once boosted or for a KO; it wins 40% against Alakazam in 20 battles), 100 screen then 300 confirm battles, 2 workers per config, 500 ms clock. Commit 865f18e plus the uncommitted change. Prediction written first: new Mewtwo 4 to 8 points better than old against the sweeper.

The machine was not quiet. The load average was 8 to 14 at the start and reached 65 during the run, from other sessions. Mewtwo fell back to the fast sim in about half the battles in both arms, which is not the configuration being measured. I stopped the run during tier 2.

| tier | arm | wins | win rate (Wilson 95%) | difference new minus old (Newcombe 95%) |
|---|---|---|---|---|
| screen, 100 each | new | 79/100 | 79% (70 to 86%) | +6 points (-6 to +18) |
| screen | old | 73/100 | 73% (64 to 81%) | |
| confirm, stopped early | new | 123/177 | 69% (62 to 76%) | -3 points (-12 to +6) |
| confirm | old | 136/187 | 73% (66 to 79%) | |

Fallbacks per arm (challenger decisions): screen new 406, old 899; confirm new 1,317, old 1,363. The confirm tier alone is the verdict, and it shows no measured difference with an interval of about 18 points. It cannot tell a 5-point change from none. The ydsouzaBot style is not shown to be fixed. The Arceus A/B, the head-to-head against the unchanged bot, and the 300-battle runs need a quiet machine and have not been run. `arceus_old.py` is ready for them (`ArceusOld`, sweep 0).

## Files

- `diagnose.py`: the diagnostic above.
- `arceus_old.py`, `mewtwo_old.py`: control agents with the old evaluation.
- `mewtwo-vs-sweeper/`: the partial A/B, with per-battle JSONL and logs.

Tests: `tests/test_search_bot.py` has new tests for the threat count, HP scaling, unreachable targets, both sides, and the zero setting. The full suite passed (670 tests) except one fake in `tests/test_arceus.py` that did not accept the new `heuristic_roles` argument; that is fixed and passes.
