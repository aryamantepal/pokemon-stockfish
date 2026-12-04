# Engine fidelity

How often the fast engine (`DeterministicEngine.step`, SearchBot's lookahead model when Showdown isn't installed) agrees with real Pokémon Showdown, turn by turn ([#44](https://github.com/aryamantepal/pokemon-stockfish/issues/44)). Mechanic PRs should re-run this and update the table, and note any speed regression.

```bash
python -m arena.fidelity                                   # offline, on the recorded fixture
python -m arena.fidelity --engine showdown-sim             # the same for Showdown's own sim (needs Node + scripts/setup_showdown.sh)
python -m arena.fidelity --record --port 8000 --matches 20 # re-record from a local Showdown server
```

**Fixture:** [`arena/fixtures/fidelity-gen9randombattle.json.gz`](../arena/fixtures/fidelity-gen9randombattle.json.gz), 20 `gen9randombattle` battles (HeuristicBot vs MaxPowerBot, 376 turns, 74 KB), recorded 2026-10-19 on the pinned Showdown commit (`3a766f2cfb`) with `poke-env` 0.16.1. For each turn where both sides chose an action it stores each side's own view before the turn (exact stats and HP, converted with `BattleState.from_poke_env`), both actions, which side acted first, and every Pokémon's HP after the turn. Re-recording plays new random battles, so compare numbers on the same fixture.

**How a turn is scored:** the turn is replayed through `step` with 32 seeds (damage rolls, accuracy and speed ties are random).

| Metric | Agrees when |
|---|---|
| HP after turn | Each active Pokémon's HP after Showdown's turn, end-of-turn effects included, is within 2% of max HP of some sampled engine outcome. Two checks per turn. |
| Faints | Which sides lost a Pokémon matches the engine's most common outcome. |
| Move order | On turns where both sides chose a move, the side that acted first (`\|move\|` or `\|cant\|`) matches `DeterministicEngine.p1_moves_first`. |

`step` does not report move order, so the harness calls `p1_moves_first` on the two actives (with their moves' priority) directly. The fixture was recorded before moves carried priority and status, so those fields come from poke-env's move data on load.

## Results (2026-10-19)

| Metric | Baseline | + priority, crits, status (#68) |
|---|---|---|
| HP after turn | 60.6% | 67.4% |
| Faints | 81.9% | 81.4% |
| Move order | 93.7% (363 turns) | 94.5% |
| Engine speed | ~6,500 turns/s | ~6,100 turns/s (one `step` call, Apple M5, Python 3.14) |

HP misses come from mechanics the engine does not model, such as Leftovers and Life Orb, abilities, stat-boosting moves and Choice/Assault Vest/Eviolite multipliers. Of the 23 move-order misses at baseline, 9 are Choice Scarf, 8 are speed ties (the engine's coin flip guessed wrong), and the rest are priority (Sucker Punch, Prankster) or abilities. The bots rarely switch (13 of 376 turns), so switch-in effects such as hazards are barely covered.

## Showdown's own simulator as the model (#69)

`pkmn_engine/showdown_sim.py` (`ShowdownSimEngine`) has the same `step` contract but plays the turn on Showdown's simulator in a persistent Node process (`pkmn_engine/showdown_sim.js`, the pinned `.showdown` checkout; `SHOWDOWN_DIR` overrides the path). Each step plays on a fresh `Battle` built from the two views (the pairs of one `step_many` call play on copies of one built battle, with the same results as a build each), fills what a view doesn't know (an opponent's item, ability, Tera type and unrevealed moves) from a seeded gen9 random-battle set consistent with the revealed moves, and patches HP, stats, status, boosts, PP, Tera, weather, terrain and side conditions. `step_many` plays several action pairs from one position in one round trip, sharing the sampled sets. Its result also reports which side moved first, so move order is measured from the sim.

| Metric | Fast engine (#68) | Showdown sim, 2026-10-20 | Showdown sim, 2026-11-26 |
|---|---|---|---|
| HP after turn | 67.4% | 94.7% | 96.1% |
| Faints | 81.4% | 91.2% | 92.8% |
| Move order | 94.5% | 97.8% | 97.8% |
| Speed | ~6,100 turns/s | ~580 turns/s one `step` at a time; ~1,200 pairs/s with `step_many` and hidden opponent info (Apple M5, Node 26) | ~1,030 turns/s one `step` at a time (`python -m arena.fidelity --engine showdown-sim`, Apple M5, Node 26.5); `step_many` not re-timed |

The 2026-11-26 column is the current `main` on the same fixture. The fast engine reproduced its 67.4% / 81.4% / 94.5% that day (about 5,500 turns/s). Hypothesis, not bisected: the sim's gain since October comes from later changes to `pkmn_engine/showdown_sim.py` (#107, #124, #126, #128). The speed figures depend on the machine and what else it is running.

SearchBot looks ahead on the Showdown sim whenever it is installed: in real battles that took it from 57% to 74% against HeuristicBot (`docs/showdown-baselines.md`). A move choice `unrevealedK` plays the Kth move of the active's sampled set that the view doesn't list, so a searcher can try replies it hasn't seen.

The fixture's views are both sides' own, so this measures mechanics, not hidden-information sampling (only Tera types, which the fixture lacks, are sampled). The sim loses what a `BattleState` can't carry: volatiles (Substitute, Choice lock, Encore, confusion, Leech Seed...), turns left on weather, terrain and screens, and the opponent's unrevealed bench. A live `BattleState` also carries how long each Pokémon has been out and its Protect streak (#107), so Fake Out and Protect repeat as Showdown plays them; the fixture records neither, so there Fake Out always works. A forced switch is a switch-in with no turn; a mid-turn switch (U-turn) takes Showdown's default replacement.
