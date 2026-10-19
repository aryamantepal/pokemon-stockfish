# Engine fidelity

How often the fast engine (`DeterministicEngine.step`, the model SearchBot and ChampBot look ahead with) agrees with real Pokémon Showdown, turn by turn ([#44](https://github.com/aryamantepal/pokemon-stockfish/issues/44)). Mechanic PRs should re-run this and update the table, and note any speed regression.

```bash
python -m arena.fidelity                                   # offline, on the recorded fixture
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

HP misses come from mechanics the engine does not model yet, such as Leftovers and Life Orb, crits, abilities, status and stat-boosting moves, and Choice/Assault Vest/Eviolite multipliers. Of the 23 move-order misses, 9 are Choice Scarf, 8 are speed ties (the engine's coin flip guessed wrong), and the rest are priority (Sucker Punch, Prankster) or abilities. The bots rarely switch (13 of 376 turns), so switch-in effects such as hazards are barely covered.
