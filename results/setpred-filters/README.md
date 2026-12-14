# Opponent-set evidence filters (#198, set prediction step 2)

The set sampler (`consistentSet` in `pkmn_engine/showdown_sim.js`) now takes evidence from the battle, per opposing
Pokemon: items its play rules out, and hits its set has to explain. Off by default. This is the offline measurement on
the same 269 held-out battles as [`results/setpred-audit/`](../setpred-audit/README.md); nothing has been played with it.

```
python -m agents.setpred.audit --decisions data/rank-selfplay --out results/setpred-filters --every 1 --samples 8 --workers 1 --filters
python -m agents.setpred.filter_check --decisions data/rank-selfplay --out results/setpred-filters
```

Run on one worker: 202 s for the audit. Files: `summary.json` (audit, all tables), `filter_check.json` (does the evidence
ever rule out the truth), `ablations.json` (rules alone, damage alone). Tests: `tests/test_set_beliefs.py`.

## Result

`before` is the sampler with no evidence (8 draws a row, as in the first audit); `after` is the same draws, same seeds,
with the filters. 76,902 rows. 95% percentile bootstrap over battles, 2,000 resamples. The difference is paired.

| metric | before | after | difference |
|---|---|---|---|
| item | 0.773 [0.759, 0.788] | 0.791 [0.777, 0.805] | +0.018 [+0.013, +0.022] |
| ability | 0.953 [0.946, 0.959] | 0.954 [0.947, 0.961] | +0.001 [+0.000, +0.002] |
| Tera type | 0.583 [0.572, 0.596] | 0.585 [0.574, 0.597] | +0.002 [+0.001, +0.003] |
| unrevealed-move recall | 0.796 [0.789, 0.803] | 0.800 [0.793, 0.807] | +0.004 [+0.003, +0.006] |
| unrevealed-move precision | 0.797 [0.790, 0.804] | 0.801 [0.794, 0.808] | +0.004 [+0.003, +0.006] |
| exact (whole hidden part) | 0.433 [0.421, 0.444] | 0.438 [0.426, 0.450] | +0.005 [+0.003, +0.007] |

The gain is small and real. It is item accuracy, for the rows that have evidence (41,254 of 76,902):

| metric | before | after | difference |
|---|---|---|---|
| item | 0.838 [0.819, 0.857] | 0.875 [0.857, 0.892] | +0.037 [+0.027, +0.046] |
| exact | 0.505 [0.487, 0.522] | 0.514 [0.496, 0.531] | +0.009 [+0.006, +0.012] |

By revealed moves (before -> after, difference):

| revealed | rows | item | Tera type | move recall | exact |
|---|---|---|---|---|---|
| 0 | 9,507 | 0.701 -> 0.701 (+0.000) | 0.534 -> 0.534 | 0.763 -> 0.763 | 0.248 -> 0.249 |
| 1 | 31,585 | 0.728 -> 0.744 (+0.016) | 0.576 -> 0.577 | 0.796 -> 0.800 | 0.368 -> 0.373 |
| 2 | 21,424 | 0.852 -> 0.884 (+0.033) | 0.588 -> 0.593 | 0.796 -> 0.803 | 0.464 -> 0.472 |
| 3 | 10,583 | 0.928 -> 0.952 (+0.024) | 0.641 -> 0.641 | 0.829 -> 0.835 | 0.633 -> 0.638 |
| 4 | 3,780 | 0.956 -> 0.969 (+0.012) | 0.641 -> 0.640 | n/a | 0.721 -> 0.723 |

The gap before any move is revealed does not move: nothing has happened yet, so there is no evidence. The true-role
headroom (86.2% item, 50.1% exact) is far above this, so most of the gap is the role, not the item.

Ablation (all rows, item difference): item rules alone +0.009 [+0.006, +0.012]; damage inference alone +0.012
[+0.008, +0.017]; both +0.018. Exact: +0.003 and +0.003 alone, +0.005 together.

## The evidence

Kept by `SetBeliefs` (`pkmn_engine/set_beliefs.py`), one per opposing Pokemon, from the state each decision against the
previous one and `state.last_turn_moves`. Any doubt gives no evidence.

| rule | what it rules out | when | times it fired | wrong against the truth |
|---|---|---|---|---|
| `boots` | Heavy-Duty Boots | it came in under Stealth Rock or Spikes and lost HP, with no attack of ours, no status, no chip weather | 83 | 0 of 83 |
| `assault_vest` | Assault Vest (unless Klutz) | it chose a status move | 817 | 0 of 814 |
| `choice` | the three Choice items (unless Klutz) | two different moves in one stay, no item move (Trick, Knock Off, ...) | 1,117 | 5 of 1,115 |
| `leftovers` | Leftovers (unless Klutz) | HP below max, nothing hurt it, no heal | 80 | 1 of 79 |
| `black_sludge` | Black Sludge on a Poison type | the same | 3 | 0 of 3 |
| `life_orb` | Life Orb (unless Magic Guard, Sheer Force, Klutz) | its attack hit us and its HP did not fall | 279 | 0 of 278 |
| `damage` | sets whose (item, ability) cannot make the observed drop | a plain hit between the two actives | 2,388 hits | 17 of 2,385 |

"Times it fired" counts new pieces of evidence over the 538 side-views (each side of each battle). "Wrong" is from
`filter_check.json`: the evidence checked against the true set at the end of each battle. 0.5% of choice rules, 0.7% of
hits and 1 leftovers rule contradicted the truth. Left as is, they cost an occasional true set.

Damage inference replays the hit on Showdown's own `getDamage` (a one-on-one battle built from the two views, our mon
with its known set, theirs with the candidate item and ability; the random-battle stats and level are in the view). A
candidate fits when the observed HP drop is inside [minimum roll without a crit, maximum roll with a crit], widened by 8%
and by slack for end-of-turn effects (weather chip, burn and poison, Leftovers, Sitrus Berry with Cheek Pouch, grassy
terrain). Life Orb on the defender shifts the window by 10% when its attack is known to have hit.

What gives no hit: a drop under the chip it could be, a KO or a drop to 1 HP (Sash, Sturdy, Endure), a status move on
either side, one side switching, a boost change that is not the move's own, tox, Leech Seed, binds, Substitute, Knock Off
or Trick on the species, variable-power and multi-hit moves, charge turns, Foul Play. A candidate with an ability the
one-on-one replay cannot play (Sheer Force, Protean, Analytic, Disguise, Protosynthesis, ...) is never ruled out. The
view gives the opponent's HP in whole percents, so its drops carry 1% of slack.

## How the sampler uses it

Each draw that breaks a rule or a hit is thrown away. If no draw fits at the level that keeps the revealed moves, item,
ability and Tera type, the evidence is dropped and the draw is the old one (`evRelaxed`); the sampler never gives up a
revealed fact to keep a rule. Of 328,344 draws that carried evidence, 3,474 (1.06%) had to relax. Draws rejected, by rule:
choice 99,696, damage 540,943, leftovers 31,011, life orb 3,968, boots 645, assault vest 36 (a draw can be thrown away
many times before one fits; `summary.json` has `sampler_stats.filtered`).

## Turning it on

`SETPRED_FILTERS=1` in the environment, or `set_filters = True` on a `PokeChampNoLLM` subclass (`Arceus` included).
The agent then runs `SetBeliefs(max_obs=6)` in `choose_action` and the evidence rides in every `step` and `sample`
request. Default is off; no hosted bot changed.

## What the logs lacked

The decision logs hold a state per decision: HP, status, boosts, items as revealed, side conditions, and
`last_turn_moves`. No protocol events, so no crit or miss flags, no heal or recoil lines, no consumed items, no
volatiles (Substitute, Leech Seed), and the opponent's HP in whole percents. Everything above is rebuilt from state
differences, which is why the rules are conservative. For future runs `BattleState` now carries `last_turn_events` (the
previous turn's raw protocol events) and the decision log writes it when it is not empty. Rules that read it (an exact
`-heal` or recoil line instead of an HP diff) are not written.

## Limits

- Not battle-tested. The sampler is slower with evidence (a replay per distinct candidate item and ability per hit, cached);
  the audit did not time it. Each hit adds a block of JSON (both Pokemon) to every request, hence `max_obs=6` in the agent; its size was not measured.
- The audit uses 8 draws per row on rows from both sides; a search samples a different mix.
- The damage window is wide (a crit may be in it), so it rules out fewer sets than a damage range would if crits and
  misses were logged.
