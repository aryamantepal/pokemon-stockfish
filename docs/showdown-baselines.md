# Showdown baselines

Real battles on a local Pokémon Showdown server (the referee), measured 2026-10-15 for #42.

- **Server:** `smogon/pokemon-showdown` at commit `3a766f2cfb` (pinned in `scripts/setup_showdown.sh`), started with `--no-security`.
- **Clients:** `poke-env` 0.16.1. Every agent gets a 500 ms hard deadline per decision; three consecutive misses forfeit the battle (same policy as the fast sim's `TimedAgentWrapper`).
- **Schedule:** one battle at a time, so no agent competes with another for CPU.
- **Reproduce:**

  ```bash
  scripts/setup_showdown.sh
  (cd .showdown && node pokemon-showdown start --no-security)   # in another terminal
  python -m arena.round_robin --matches 100
  python -m arena.round_robin --matches 100 --format gen9ou --team arena/teams/gen9ou-sample.txt
  ```

No battle crashed or stalled, and every agent shows 0 timeouts, forfeits, illegal actions and agent errors in the tables below (all four are counted by the harness).

### Showdown round-robin: gen9randombattle, 100 battles per pair (1 min)

Win rate of the row agent against the column agent (games won / played).

| | random | max-power | v0-heuristic | v1-search |
|---|---|---|---|---|
| **random** | — | 11% (11/100) | 2% (2/100) | 6% (6/100) |
| **max-power** | 89% (89/100) | — | 10% (10/100) | 19% (19/100) |
| **v0-heuristic** | 98% (98/100) | 90% (90/100) | — | 69% (69/100) |
| **v1-search** | 94% (94/100) | 81% (81/100) | 31% (31/100) | — |

| Agent | Games | Wins | Win rate | Timeouts | Forfeits | Illegal actions | Agent errors |
|---|---|---|---|---|---|---|---|
| random | 300 | 19 | 6.3% | 0 | 0 | 0 | 0 |
| max-power | 300 | 118 | 39.3% | 0 | 0 | 0 | 0 |
| v0-heuristic | 300 | 257 | 85.7% | 0 | 0 | 0 | 0 |
| v1-search | 300 | 206 | 68.7% | 0 | 0 | 0 | 0 |

In `gen9ou` both sides use the same team ([`arena/teams/gen9ou-sample.txt`](../arena/teams/gen9ou-sample.txt)) so that team quality is not a factor. Two things still differ from a clean test of play: team preview is not agent-controlled (poke-env picks a random lead order for both sides), and hidden opponent stats are estimated with Random Battle spreads (84 EVs, neutral nature), which understates fully invested `gen9ou` sets.

### Showdown round-robin: gen9ou, 100 battles per pair (1 min)

Win rate of the row agent against the column agent (games won / played).

| | random | max-power | v0-heuristic | v1-search |
|---|---|---|---|---|
| **random** | — | 10% (10/100) | 1% (1/100) | 3% (3/100) |
| **max-power** | 90% (90/100) | — | 2% (2/100) | 4% (4/100) |
| **v0-heuristic** | 99% (99/100) | 98% (98/100) | — | 58% (58/100) |
| **v1-search** | 97% (97/100) | 96% (96/100) | 42% (42/100) | — |

| Agent | Games | Wins | Win rate | Timeouts | Forfeits | Illegal actions | Agent errors |
|---|---|---|---|---|---|---|---|
| random | 300 | 14 | 4.7% | 0 | 0 | 0 | 0 |
| max-power | 300 | 96 | 32.0% | 0 | 0 | 0 | 0 |
| v0-heuristic | 300 | 255 | 85.0% | 0 | 0 | 0 | 0 |
| v1-search | 300 | 235 | 78.3% | 0 | 0 | 0 | 0 |

### HeuristicBot after the accuracy fix (#44), gen9randombattle, 100 battles per pair

Re-measured 2026-10-19 with the same setup, after HeuristicBot stopped applying move accuracy twice. Only HeuristicBot's pairs were re-run; the other pairs above are unchanged. No timeouts, forfeits, illegal actions or agent errors.

| HeuristicBot vs | Before | After |
|---|---|---|
| random | 98% (98/100) | 97% (97/100) |
| max-power | 90% (90/100) | 88% (88/100) |
| v1-search | 69% (69/100) | 68% (68/100) |
| **Overall** | 85.7% (257/300) | 84.3% (253/300) |

The change is within noise at this sample size. With these pairs, the Random Battle totals are: random 6.7%, max-power 40.0%, v0-heuristic 84.3%, v1-search 69.0%.

### SearchBot's search rewrite (#44), gen9randombattle

Measured 2026-10-19 with the same setup (Showdown on port 8006), after SearchBot moved to sampled one-turn lookahead (see AGENTS.md). Each row is 200 battles against HeuristicBot; up to four series ran in parallel, one battle at a time per series. Every run had 0 timeouts, forfeits and illegal actions. Runs marked † had 32–46 agent errors per 200 battles (no opponent reply when the opponent's active had fainted, so the harness played a random move); the final version fixes it.

| SearchBot variant vs HeuristicBot | Win rate | Avg decision latency |
|---|---|---|
| Before (one sample per branch, worst case only) | 27.5% (55/200) | 3 ms |
| Sampled; worst case only † | 53.0% (106/200) | 99 ms |
| Sampled; average reply only † | 53.5% (107/200) | 97 ms |
| Sampled; worst case + average, 50/50 † | 57.0%, 59.0%, 54.0% (338/600) | 97–99 ms |
| Same, plus a second turn where both sides play their most damaging move † | 52.5% (105/200) | 161 ms |
| 50/50, without guessing the opponent's unrevealed attacks † | 45.0% (90/200) | 62 ms |
| **Final (50/50, error fixed)** | **55.0% (330/600: 58.5%, 54.0%, 52.5%)** | **95–99 ms** |

The final SearchBot against the other bots, 100 battles each: random 97% (97/100), max-power 87% (87/100). The search budget is 250 ms (the deadline is 500 ms), and the average decision takes about 100 ms because small positions finish all 16 samples early.

With these pairs (HeuristicBot vs SearchBot = 45%, from the 600 battles above), the Random Battle totals, as the mean of per-pair rates, are: random 5.7%, max-power 38.0%, v0-heuristic 76.7%, v1-search 79.7%.

### SearchBot looks ahead on Showdown's own simulator (#44), gen9randombattle

Measured 2026-10-20 with the same setup, after SearchBot switched its lookahead from the fast sim to `ShowdownSimEngine` (#71), which predicts HP after a turn right 95% of the time instead of 67% (see `docs/engine-fidelity.md`). The opponent's unrevealed moves come from Showdown's sampled random-battle set rather than guessed STAB attacks. Each sampling round is one `step_many` call, so the bot gets about 5–6 rounds per decision instead of up to 16. Up to six series ran in parallel. Every run had 0 timeouts, forfeits, illegal actions and agent errors, and no decision fell back to the fast sim.

| SearchBot vs HeuristicBot | Win rate | Avg decision latency |
|---|---|---|
| Fast-sim lookahead (control, run alongside the next row) | 57.0% (114/200: 58%, 56%) | 146–148 ms |
| Showdown-sim lookahead, first version | 74.0% (222/300: 69.3%, 73.3%, 80.0%, 73.3%) | 226–228 ms |
| **Showdown-sim lookahead, final (after code review)** | **78.0% (156/200: 76%, 80%)** | **231–233 ms** |

The final version differs from the first in robustness fixes from code review: it falls back to the fast sim when the opponent has no known Pokémon left or a sampling round can't finish in time, and an opponent with no revealed moves no longer counts one of its sampled moves twice. Over the 752 decisions of the fidelity fixture, a decision takes 222 ms on average, 250 ms at the 95th percentile and 361 ms at most (deadline 500 ms). The final SearchBot against the other bots, 100 battles each: random 98% (98/100), max-power 97% (97/100).

The first runs found two crashes in `ShowdownSimEngine` that the fidelity fixture never reached: a Terastallized Pokémon's lowercase Tera type (Tera Blast) and a side whose known Pokémon had all fainted. Both are fixed.

With these pairs (HeuristicBot vs SearchBot = 22%), the Random Battle totals, as the mean of per-pair rates, are: random 5.3%, max-power 34.7%, v0-heuristic 69.0%, v1-search 91.0%.

### SearchBot no longer counts an opponent with unrevealed moves as harmless (#44), gen9randombattle

Measured 2026-10-20 with the same setup. On Showdown-sim lookahead, SearchBot's race-to-KO term used only the opponent's revealed moves, so an opponent that hadn't attacked yet could never win the race. Now, while the opponent has unrevealed moves, it also gets a stand-in STAB attack of each of its types it hasn't shown an attack of (the guess the fast-sim lookahead already used); the sampled rollouts are unchanged. Each version played 800 battles in four series (two of 100, then two of 300), six series in parallel with the other versions. Every run had 0 timeouts, forfeits, illegal actions and agent errors; 2 of the fix's decisions, each the first of a series before the bot had a timing estimate, fell back to the fast sim.

| SearchBot vs HeuristicBot | Win rate | Avg decision latency |
|---|---|---|
| Before (the version above, re-run as a control) | 70.3% (562/800) | 229–232 ms |
| **Stand-in attacks for unrevealed slots** | **77.8% (622/800)** | **231–232 ms** |
| Alternative: the moves Showdown sampled for that rollout (not merged) | 76.8% (614/800) | 230–231 ms |

The 7.5-point gain is about 3.4 standard errors. The two fixes are within noise of each other, so the simpler one (one file, no change to `ShowdownSimEngine`'s result) was merged. The control's 70.3% over 800 battles suggests the earlier 78% over 200 was a lucky draw for the old version. With the fix, HeuristicBot vs SearchBot is 22% as before, so the totals above are unchanged.

### SearchBot scores stat boosts and entry hazards (#89), gen9randombattle

Measured 2026-10-26 with the same setup (three Showdown servers, 500 ms). Before, `evaluate_state` saw boosts only when they flipped the KO race and ignored hazards. Now it adds, for each active Pokémon, 0.15 per doubling of its attacking stat, Defense, Sp. Def and Speed (scaled by its HP), and for each side half of what its healthy bench would lose switching into Stealth Rock (scaled by Rock effectiveness), Spikes, Toxic Spikes and Sticky Web, counting Pokémon it hasn't revealed. 800 battles each in three series (267, 267, 266), the control and the change running at the same time, each pair on one server.
| SearchBot vs HeuristicBot | Win rate | Timeouts | Forfeits | Avg decision latency |
|---|---|---|---|---|
| `main` (control) | 76.2% (610/800: 76.0%, 77.9%, 74.8%) | 0 | 0 | 224 ms |
| Boosts and hazards scored | 79.5% (636/800: 79.8%, 82.4%, 76.3%) | 0 | 0 | 224 ms |

The 3.3-point gap is about 1.6 standard errors, so it is within noise. An earlier attempt with the same idea and slightly different weights (0.12 per doubling with no HP scaling, 0.04 to 0.06 per hazard per bench Pokémon) scored 73.9% (591/800) against 75.9% (607/800) for its control. Pooled, the two versions went 1227/1600 (76.7%) against 1217/1600 (76.1%) for their controls. Weights were not tuned on these battles.

### SearchBot values a voluntary switch by the next turn (#77), gen9randombattle

Measured 2026-11-11 with the same setup (three Showdown servers, 500 ms). Before, a voluntary switch was scored only by the position one turn after it. Now the best two switches within 0.75 of the best action also get a second turn: the switch-in's best move after the opponent's worst reply, the way a forced switch is valued. The first turn gets 70% of the 250 ms budget when a switch is possible, and the second turn must finish within 1.3 times the budget. A variant that also gave the best stay-in move a second turn (so every candidate is judged on the same horizon) was run as well. 800 battles each in three series (267, 267, 266), each change running at the same time as a control on the same server. The control ran twice, once beside each change.

"KO'd before moving" counts a turn where the Pokémon stayed in and fainted to a move before it acted (see `challenger_switching` in `arena/runner.py`), which only happens to the slower side or against priority. It is not tied to a bad matchup, so it also counts unlucky turns.

| SearchBot vs HeuristicBot | Win rate | Voluntary switches per battle | KO'd before moving per battle (per 100 turns) | Timeouts | Avg decision latency |
|---|---|---|---|---|---|
| `main` (control, beside the switch-only change) | 79.0% (632/800) | 4.21 | 1.26 (5.33) | 1 | 221 ms |
| Second turn for close switches | 78.1% (625/800) | 5.14 | 1.24 (5.47) | 0 | 230 ms |
| `main` (control, beside the variant) | 78.9% (631/800) | 4.17 | 1.21 (5.10) | 0 | 221 ms |
| Second turn for close switches and the best stay-in move | 77.1% (617/800) | 5.55 | 1.28 (5.43) | 0 | 226 ms |

Neither change moved the win rate or the KO count: the gaps are 0.9 and 1.8 points against a standard error of about 2 points on the difference, and the KO'd-before-moving rate is flat. The change does make the bot switch more (about one more voluntary switch per battle). Every run had 0 forfeits, illegal actions and agent errors. The one timeout was in a control series. The second turn adds about 9 ms on average. Terastallization on turns 1 or 2 fell from 304 battles in the two controls (of 1600) to 126 and 89 in the changes (of 800 each); that was not a goal and is not explained. The "KO'd before moving" measure is the one the issue asked for; it did not separate the versions, so the stay-in weakness reported in #77 is not shown to come from a one-turn horizon.

## Reading the numbers

- **These are win rates, not Elo.** With four bots and one run each, a ranking model adds little; we can fit Bradley–Terry once more agents exist (see AGENTS.md, Prior art and references).
- **Sample size:** at 100 games, a 95% interval on a win rate near 50% is about ±10 points. An earlier run of the same `gen9ou` setup had SearchBot ahead of HeuristicBot 57–43; this one has it behind 42–58. That head-to-head is noise at this sample size.
- **SearchBot (Tier 1) beats HeuristicBot (Tier 0) in Random Battles:** 77.8% over 800 battles looking ahead on Showdown's own simulator, with unrevealed opponent moves counted in the KO race (70.3% over 800 without; earlier 78% over 200 and 74% over 300), against 57% for the same search on the fast sim in a concurrent control. On the fast sim it was 55% over 600 battles (95% interval about ±4 points), up from 27.5%. Before, it lost about 70–30: adding priority, crits and status to the fast sim (#68) left it at 26%, while fixing the search (several samples per branch, an evaluation with status and the KO race, guessed opponent attacks) moved it past 50%. Guessing unrevealed opponent attacks matters most (45% without it); a second greedy turn and pure worst-case or pure average scoring did not help (#44).
- Both sides of every pair use the same agent code as the fast-sim harness; only the referee changed.
