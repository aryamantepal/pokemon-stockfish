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

## Rerun, 2026-11-28 (both arms side by side, so machine load hits them equally)

Commit a2fe888. Machine shared with other sessions (load average about 6 to 9). Each arm 2 battles at a time, both arms at once.

**Arceus** (`arceus-vs-sweeper/`, 60 s clock, `ARCEUS_SIM_WORKERS=1`). Prediction, written first: new 3 to 8 points better against SetupSweeper, within 3 points against Mewtwo. No fast-sim fallbacks and no timeouts in either arm.

| tier | old | new | new minus old (95%) |
|---|---|---|---|
| screen, 100 each vs SetupSweeper | 77/100 | 81/100 | +4.0 (-7.3 to +15.2) |
| confirm, 200 fresh each vs SetupSweeper | 145/200 | 162/200 | **+8.5 (+0.2 to +16.7), p = 0.04** |
| held out, 100 each vs Mewtwo | 55/100 | 49/100 | -6.0 (-19.4 to +7.7) |

**Mewtwo** (`mewtwo-vs-sweeper-2/`, 500 ms clock). Prediction: new 4 to 8 points better against SetupSweeper, within 3 against Alakazam.

| tier | old | new | new minus old (95%) | fast-sim fallbacks old / new |
|---|---|---|---|---|
| screen, 100 each vs SetupSweeper | 53/100 | 68/100 | +15.0 (+1.5 to +27.8) | 2,281 / 2,055 |
| confirm, 200 fresh each vs SetupSweeper | 156/200 | 167/200 | +5.5 (-2.3 to +13.2), no measured difference | 458 / 575 |
| held out, 100 each vs Alakazam | 77/100 | 76/100 | -1.0 (-12.7 to +10.7) | 220 / 143 |

The fallbacks are now about even between arms. Old Mewtwo's 53% in the screen against 78% in the confirm tier, with about 4 times the fallbacks, says load still weakens Mewtwo on the 500 ms clock.

Reading: the change helps Arceus against a setup sweeper (+8.5, p = 0.04). For Mewtwo every complete run points the same way (+6, +15, +5.5) without a significant confirm tier. Arceus's -6 against Mewtwo is not significant but needs ruling out; `arceus-vs-mewtwo-300/` runs 300 more each.

**Arceus against Mewtwo, 300 more each** (`arceus-vs-mewtwo-300/`, `arena.run --engine local --workers 2 --timeout 60`, both arms at once): new 172/300 (57.3%), old 160/300 (53.3%), +4.0 points (-3.9 to +11.9). No timeouts, unplayed battles or fallbacks. The -6 in the 100-battle held-out check was noise: the change does not cost Arceus against Mewtwo.
