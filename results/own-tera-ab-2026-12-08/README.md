# Reading our own Tera type from the request (#173)

Showdown's request lists each of our Pokémon's Tera type, but poke-env 0.16.1 ignores it, so `BattleState` had our Tera type unknown until that Pokémon Terastallized and the lookahead sampled a guess. `BattleState.from_poke_env` now reads `side.pokemon[].teraType` from the request, and the lookahead treats it as evidence in `ShowdownSimEngine`. On the fast sim, Tera typing now applies, which it did not with no type set.

## Method

Mewtwo (`v1-search`) and Arceus (`v2-pokechamp`), each in a fixed arm and a current arm, against Mewtwo with the old behaviour in every arm. `--engine local --workers 1 --seed 173500 --matches 300`, `--timeout 0.5` for Mewtwo and `--timeout 10` for Arceus, `LANGFUSE_HOST=` empty. The two arms of a pair ran at the same time and are compared with `arena.paired`.

```bash
# fixed arm
POKEMON_IGNORE_OWN_TERA=benchmark python -m arena.run --challenger <bot> --benchmark v1-search --engine local --workers 1 --timeout <t> --matches 300 --seed 173500 --results-jsonl <bot>-fixed.jsonl
# current arm (old behaviour on both sides)
POKEMON_IGNORE_OWN_TERA=1 python -m arena.run ... --results-jsonl <bot>-current.jsonl
```

`POKEMON_IGNORE_OWN_TERA=1` restores the old behaviour for every side. `=benchmark` does it only for the benchmark seat in `arena/local.py`.

## Results

| Bot | Fixed | Current | Fixed minus current (95%) | Fixed-only / current-only wins | McNemar p |
|---|---|---|---|---|---|
| Mewtwo | 152/300 (50.7%) | 150/300 (50.0%) | +0.7 points (-6.7 to +8.0) | 64 / 62 | 0.93 |
| Arceus | 167/300 (55.7%) | 154/300 (51.3%) | +4.3 points (-3.0 to +11.7) | 70 / 57 | 0.29 |

Both differences are within noise. Neither bot got worse.

Tera uses (battles with at least one, and how many of those uses came on turns 1 or 2):

| Arm | Battles with a Tera | Turns 1-2 |
|---|---|---|
| Mewtwo fixed | 297/300 | 86 (28.7%) |
| Mewtwo current | 296/300 | 75 (25.0%) |
| Arceus fixed | 300/300 | 176 (58.7%) |
| Arceus current | 299/300 | 177 (59.0%) |

Mewtwo's Tera turn moves slightly earlier. Arceus's does not move. I did not measure how many Terastallizations swing a KO.

Decision time, average: Mewtwo 215 ms fixed and 219 ms current; Arceus 626 ms and 627 ms. No forfeits in any arm.

## Load

Load average at the start and end of each pair, on a shared machine:

- Mewtwo pair: 10.60 at start (15:16), 19.55 at end (15:59).
- Arceus pair: 19.55 at start, 17.65 at end (17:49).

Raw results and run output are in this directory.

## Decision

A correctness fix with no measured loss, so it ships as the default. The env var stays for A/B runs.
