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

### SearchBot knows how long a Pokémon has been out and its Protect streak (#107), gen9randombattle

Measured 2026-11-12 with the same setup (three Showdown servers, 500 ms). Before, the lookahead rebuilt each position as if every Pokémon had just come in with no Protect streak, so Fake Out and First Impression always worked and Protect always succeeded. A black-box agent saw SearchBot repeat these and fail (#77). Now `BattleState` carries `active_turns` and `protect_counter` from poke-env, and `ShowdownSimEngine` sets Showdown's move counter and Protect's stall counter from them. 800 battles each in three series (267, 267, 266), the control (`main`) and the change running at the same time, each pair on one server. `arena.run` now also counts, from the protocol, the challenger's moves that failed for a missing counter.

| SearchBot vs HeuristicBot | Win rate | Moves that failed (first-turn / Protect / Curse) | Per battle | Timeouts | Avg decision latency |
|---|---|---|---|---|---|
| `main` (control) | 78.8% (630/800: 82.4%, 74.5%, 79.3%) | 166 (21 / 142 / 3) | 0.21 | 0 | 221 ms |
| Turns out and Protect streak carried | 79.6% (637/800: 81.3%, 79.0%, 78.6%) | 57 (0 / 48 / 9) | 0.07 | 1 | 221 ms |

The win rates are within noise (the standard error of a difference is about 2 points). The failed moves per battle fell by two thirds, and no Fake Out or First Impression failed in 800 battles against 21 before. The Protect failures that remain (48) include Protect used last in a turn, which always fails, and gambles the lookahead still values at one in three; the harness doesn't separate them. The one timeout was a single decision in 800 battles with six series running at once. The three Curse counts are too small to compare. In battle 11228 the lookahead did know Snorlax was at +6 and that Curse would change nothing: every move there did nothing to a Ghost, so all options scored the same and the first listed won the tie.

### Why SearchBot is KO'd before it moves (#108), gen9randombattle

Measured 2026-11-12. Diagnosis: 164 SearchBot vs HeuristicBot battles on a local Showdown with every decision's lookahead outcomes logged (each action against each opponent reply: chance our active faints, chance the opponent moves first, evaluation), joined to the protocol. They held 192 turns where SearchBot stayed in and fainted before moving (1.17 per battle, matching #104). Each was sorted by what the lookahead predicted for the move the opponent actually used.

| Cause | Turns |
|---|---|
| The lookahead gave the KO under 50% against that move (44 of them a 20 to 50% risk that came true; 19 on revealed moves, 58 on unrevealed ones) | 77 |
| It predicted a KO of 50% or more, and a switch scored better against that move, but the average over the opponent's replies preferred staying (the best switch was within 0.3 points of staying in 43 of 91 such cases, with a median gap of 0.2) | 44 |
| It predicted a KO and staying still scored best against the actual move (the switch-ins were hit as hard) | 20 |
| It predicted a KO and had no switch (last Pokémon or trapped) | 19 |
| It predicted a KO from unrevealed moves; stay and switch not separable | 15 |
| It expected to move first and did not (priority such as Sucker Punch and Bullet Punch, or a speed item) | 15 |
| Every move scored the same (the Snorlax case in #107) | 2 |

The opponent's actual move was always in the sampled sets when it was unrevealed, and the opponent was predicted faster in all but the 15 speed misses, so neither the sampled sets nor the speed estimate explain much. The KO risk is also well calibrated: staying in with a predicted 20 to 40% risk was KO'd 32% of the time (247 decisions), and 178 of the 192 KOs came from decisions where the lookahead itself saw some risk. Pokémon below half HP were KO'd before moving on 15% of stay-in turns, above half on 3%. So most of these turns are gambles the evaluation judged about even with switching, plus low-HP Pokémon with no good switch. Of the 3,832 decisions, 29 had every move scoring the same, mostly a stalemate repeated for several turns (Stealth Rock again, Rest again).

I tried the one change the diagnosis points at: weighting an action's replies by exp(-(value minus its worst reply) / 0.5) in place of the 50/50 worst-case and average mix, so a harmless reply no longer dilutes a hit. Replayed on the logged positions it moved 40 of the 192 KO turns to a switch and 50 other decisions. Live, 800 battles each in three series (267, 267, 266), control (`main`) and change at the same time on each server:

| SearchBot vs HeuristicBot | Win rate | KO'd before moving per battle (per 100 turns) | Voluntary switches per battle | Timeouts | Latency |
|---|---|---|---|---|---|
| `main` (control) | 80.8% (646/800) | 1.20 (4.90), 959 | 4.26 | 0 | 224 ms |
| Reply-weighted average (not merged) | 76.6% (613/800) | 1.22 (5.11), 972 | 4.75 | 2 | 223 ms |

It switched about half a time more per battle and the KO rate did not move, as in #104, and the win rate fell by 4.2 points (the standard error of a difference is about 2). Switching out of a hit moves the KO to the switch-in or to the next turn more often than it removes it. The change is not in `main`.

What is in `main`: when every move scores exactly the same, none of them does anything, so a switch scoring within 0.75 points of staying in now wins the tie (`NOOP_SWITCH_MARGIN`). It affects under 1% of decisions. A check of 300 battles each against a concurrent control (not powered to show a difference):

| SearchBot vs HeuristicBot | Win rate | KO'd before moving per battle (per 100 turns) | Voluntary switches per battle | Timeouts | Latency |
|---|---|---|---|---|---|
| `main` (control) | 78.7% (236/300) | 1.33 (5.65) | 4.33 | 0 | 225 ms |
| No-op tie goes to a close switch | 81.0% (243/300) | 1.21 (5.22) | 4.40 | 0 | 225 ms |

### PokeChamp (LLM minimax) against SearchBot and HeuristicBot, gen9randombattle

PokeChamp (`agents/pokechamp`) reproduces the paper's depth-1 minimax: the LLM proposes our actions, predicts the opponent's, and scores the leaves. PokeChampMCTS (`agents/pokechamp_mcts`) spends the same LLM roles on a Monte Carlo tree search. All runs used real Showdown battles with a 60 s decision clock (`--timeout 60`). Per-battle results are in `results/mcts-2026-11-17/`, `results/pokechamp-2026-11-18/`, `results/pokechamp-fixed-2026-11-18/` and `results/pokechamp-models-2026-11-19/`. Intervals are 95% Wilson intervals.

| Agent (model) | Opponent | Wins | Win rate (95% CI) | Cost per battle |
|---|---|---|---|---|
| PokeChampMCTS (Mistral Small) | SearchBot | 13/137 | 9.5% (6–16%) | $0.019 |
| PokeChampMCTS (DeepSeek chat) | SearchBot | 3/40 | 7.5% (3–20%) | $0.022 |
| PokeChamp (Mistral Small) | SearchBot | 9/100 | 9% (5–16%) | $0.028 |
| PokeChamp (Mistral Small) | HeuristicBot | 12/100 | 12% (7–20%) | $0.021 |
| PokeChamp after #122 (Mistral Small) | SearchBot | 0/24 | 0% (0–14%) | $0.029 |
| PokeChamp after #122 (Mistral Medium) | SearchBot | 3/11 | 27% (10–57%) | $0.071 |
| PokeChamp after #122 (DeepSeek chat) | SearchBot | 3/13 | 23% (8–50%) | $0.044 |

The paper's PokeChamp on Llama 3.1 8B beat its heuristic bot (Abyssal) 56% of the time in Gen 9 OU. Ours beats HeuristicBot 12% of the time in Random Battles. The logs of the 200 battles above showed three differences from the paper's code, fixed in #122:

- A parsing bug read every move the LLM named as a Tera move while Tera was available, so it Terastallized on turn 1 or 2 in every battle. After the fix the median first Tera is turn 4.
- The leaf scores used coarse 0–1 anchors, and 62% of decisions (2,680 of 4,358) tied for the best value and fell back to the first proposal. On the paper's 1–100 scale 27% tie.
- The prompt had no damage calculator lines. It now gives each move's expected damage and turns to KO both ways, and who moves first, as the paper does.

The fixed version on Mistral Small won 0 of 24 against SearchBot. At its earlier 9% rate that happens about 10% of the time, so the fixes did not show an improvement on that model. Larger models did better: Mistral Medium won 3 of 11 and DeepSeek chat 3 of 13, about 25% together (6/24) against 9% for Mistral Small over 124 battles. The samples are small; the Mistral Medium run stopped when the account's API budget ran out (14 more battles played on the fallback are left out). So the model matters more than the three bugs, and SearchBot still wins about three battles in four against the best of these. The remaining differences from the paper are the model (it used GPT-4o and Llama 8B), the format (Random Battles with sampled sets, against Gen 9 OU with usage statistics) and the opponents.

A wifi outage on 2026-11-18 ended 44 battles before PokeChamp made a decision, and the harness recorded them as losses. Those battles were replayed, and the table counts only battles that were played. The harness now marks a battle with no decision `unplayed` and leaves it out of the clean win rate.

## Reading the numbers

- **These are win rates, not Elo.** A separate [internal Bradley–Terry report](../results/cross-eval-100/report.md) now fits a pinned reference pool with held-out checks; it does not replace these win rates or measure human ladder Elo.
- **Sample size:** at 100 games, a 95% interval on a win rate near 50% is about ±10 points. An earlier run of the same `gen9ou` setup had SearchBot ahead of HeuristicBot 57–43; this one has it behind 42–58. That head-to-head is noise at this sample size.
- **SearchBot (Tier 1) beats HeuristicBot (Tier 0) in Random Battles:** 77.8% over 800 battles looking ahead on Showdown's own simulator, with unrevealed opponent moves counted in the KO race (70.3% over 800 without; earlier 78% over 200 and 74% over 300), against 57% for the same search on the fast sim in a concurrent control. On the fast sim it was 55% over 600 battles (95% interval about ±4 points), up from 27.5%. Before, it lost about 70–30: adding priority, crits and status to the fast sim (#68) left it at 26%, while fixing the search (several samples per branch, an evaluation with status and the KO race, guessed opponent attacks) moved it past 50%. Guessing unrevealed opponent attacks matters most (45% without it); a second greedy turn and pure worst-case or pure average scoring did not help (#44).
- Both sides of every pair use the same agent code as the fast-sim harness; only the referee changed.

Internal cross-evaluation: see [the reproducible local rating command](cross-eval.md). Ratings are internal to the reference pool, not Showdown ladder Elo.
