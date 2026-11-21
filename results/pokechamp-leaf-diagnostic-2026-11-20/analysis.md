Positions: 309 (93 singles, 216 pair sims in 27 groups over 9 decisions).
Ground truth, strict (revealed opponent Pokémon only): 40 playouts per position, 12360 in all: 2681 our wins, 3066 losses, 2 draws, 20 unresolved at the turn cap, 6591 unresolved with unseen Pokémon. 119 positions have no resolved playout. Mean binomial SE where defined: 1.4 points.
Ground truth, filled (unrevealed opponent bench replaced by stand-ins): 40 playouts per position, 12360 in all: 6323 our wins, 5685 losses, 33 draws, 319 unresolved at the turn cap, 0 unresolved with unseen Pokémon. 0 positions have no resolved playout. Mean binomial SE where defined: 4.8 points.

| scorer | rho vs heuristic | rho vs filled truth | best pair = heuristic's (chance) | best pair = truth's (chance) | repeat SD, pts | spread over 8 sims, pts | within-pair corr with truth | parse failures | errors |
|---|---|---|---|---|---|---|---|---|---|
| heuristic | n/a | 0.24 (n=309) | n/a | 56% (33%), 9 decisions | n/a | 0.06 (own units) vs truth 4.8 | 0.30 | 0 | 0 |

Spearman against the strict ground truth (positions with at least one resolved playout):

| scorer | rho vs strict truth | n |
|---|---|---|
| heuristic | -0.22 | 190 |

Spearman between scorers (all positions both have):

| | heuristic | ground truth |
|---|---|---|
| heuristic | 1 | 0.24 |
| ground truth | 0.24 | 1 |

No scores-*.jsonl yet, so only the heuristic row is filled in. Run score_models.py, then rerun this.

Heuristic scores: min -1.68, median 3.57, max 10.00 (not a probability).
