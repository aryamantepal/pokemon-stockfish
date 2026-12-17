# Predicting the opponent's sets (#228)

**Result: no clear gain offline, so no battles were played.** The predictor's top guess beats the set Arceus plays now by 2.8 points on items and 1.5 on unrevealed moves. The bar, set in #228 before measuring, was 3 points on both. Its odds are no better than today's sampler's: one random set from each scores the same, within 0.3 points on every part.

## What was compared

Arceus draws one random set per opponent Pokémon per decision, from Showdown's own generator, keeping a set that fits what was revealed. `pkmn_engine/set_predictor.py` counts whole sets over 600,000 generated teams, keeps those that fit the revealed moves, item, ability and Tera type, and guesses the likeliest. It also remembers lost items and uses who led.

Smogon's November 2026 chaos directory has no `gen9randombattle` file, so the counts come from the generator, which is where the sets come from.

## Numbers

269 held-out battles, Arceus v Arceus, played on 13 December 2026, after the #196 fix. Every decision of both sides: 76,902 rows, one per opponent Pokémon seen. Only parts the view did not show are scored, against the other side's own team. Intervals are 95%, resampling battles.

| Hidden part | n | Arceus now | Predictor, top guess | Gain |
|---|---|---|---|---|
| Item | 42,658 | 77.2% | 80.0% | +2.8 (+1.6 to +4.1) |
| Ability | 48,994 | 95.2% | 95.6% | +0.3 (-0.3 to +0.9) |
| Tera type | 60,257 | 58.3% | 62.0% | +3.7 (+2.1 to +5.3) |
| Unrevealed moves | 73,046 | 79.6% | 81.2% | +1.5 (+0.9 to +2.2) |
| Whole hidden part | 76,609 | 43.3% | 45.2% | +1.9 (+0.4 to +3.3) |

The "Arceus now" column agrees with #212's audit of the same battles to within 0.1 points.

Where the gain comes from:

| Hidden part | Random set from the predictor, minus now | Top guess, minus the top guess of 32 draws from today's sampler |
|---|---|---|
| Item | +0.3 (-0.0 to +0.7) | +1.6 (+0.6 to +2.7) |
| Ability | +0.0 (-0.0 to +0.1) | +0.1 (-0.5 to +0.6) |
| Tera type | +0.1 (-0.0 to +0.3) | +1.6 (-0.1 to +3.2) |
| Unrevealed moves | -0.0 (-0.1 to +0.1) | +0.2 (-0.4 to +0.8) |
| Whole hidden part | +0.2 (-0.0 to +0.4) | +1.1 (-0.3 to +2.5) |

## What it means

- Today's sampler already gives each set close to its right odds. Drawing from the generator until a set fits is the same calculation as filtering a table of its counts. Remembering lost items and using the lead added almost nothing.
- The gain is from guessing the likeliest set instead of a random one. What is left is the generator's own randomness, which revealed moves, items and abilities can't settle.
- The theory that Arceus's guesses are weak doesn't hold for revealed evidence. Indirect evidence (damage, item effects) was tried in #214: +1.8 points on items, +0.5 on the whole set.
- Being handed the true sets was worth +5.2 points v Mewtwo (-0.3 to +10.7, p = 0.074, #213). These gains close a small part of that gap, so a 500-battle test would be unlikely to show a difference.

Not tested: whether playing the top guess instead of a random set changes Arceus's win rate.

## Arceus's silent gap

On a double KO, when the opponent's next Pokémon hasn't been seen, Mewtwo records `no_known_opponent` and decides on the fast sim. Arceus records nothing: every switch scores the same and it takes the first legal one. That was 34 of 47,483 decisions, in 26 of 709 battles, in one shard of the same logs, and it took the first legal switch all 34 times. This branch doesn't change it.

## Files

- `offline.py`, `offline.json`: the check and every number above, also split by how many moves were revealed.
- `scripts/build_set_prior.js`: builds `pkmn_engine/data/randbats_set_prior_gen9.json.gz` (60 KB).
- `tests/test_set_predictor.py`: the updating logic.

```bash
PYTHONPATH=. python results/opponent-sets/offline.py --decisions data/rank-selfplay/20261213T204628-ab97fe
```
