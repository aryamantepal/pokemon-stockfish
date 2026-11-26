Positions: 309 (93 singles, 216 pair sims in 27 groups over 9 decisions).
Ground truth, strict (revealed opponent Pokémon only): 40 playouts per position, 12360 in all: 2681 our wins, 3066 losses, 2 draws, 20 unresolved at the turn cap, 6591 unresolved with unseen Pokémon. 119 positions have no resolved playout. Mean binomial SE where defined: 1.4 points.
Ground truth, filled (unrevealed opponent bench replaced by stand-ins): 40 playouts per position, 12360 in all: 6323 our wins, 5685 losses, 33 draws, 319 unresolved at the turn cap, 0 unresolved with unseen Pokémon. 0 positions have no resolved playout. Mean binomial SE where defined: 4.8 points.

| scorer | rho vs heuristic | rho vs filled truth | best pair = heuristic's (chance) | best pair = truth's (chance) | repeat SD, pts | spread over 8 sims, pts | within-pair corr with truth | parse failures | errors |
|---|---|---|---|---|---|---|---|---|---|
| heuristic | n/a | 0.24 (n=309) | n/a | 56% (33%), 9 decisions | n/a | 0.06 (own units) vs truth 4.8 | 0.30 | 0 | 0 |
| claude-haiku-5-5 | -0.12 | 0.30 (n=309) | 22% (33%), 9 decisions | 56% (33%), 9 decisions | 7.1 (n=93) | 5.95 vs truth 4.8 | -0.06 | 0 | 0 |
| claude-opus-5-5 | -0.01 | 0.48 (n=309) | 44% (33%), 9 decisions | 44% (33%), 9 decisions | 2.2 (n=93) | 3.05 vs truth 4.8 | -0.09 | 0 | 0 |
| claude-sonnet-5-5 | 0.18 | 0.47 (n=309) | 44% (33%), 9 decisions | 56% (33%), 9 decisions | 2.8 (n=93) | 4.28 vs truth 4.8 | -0.04 | 0 | 0 |
| deepseek-flash | 0.14 | 0.21 (n=309) | 44% (33%), 9 decisions | 78% (33%), 9 decisions | 8.0 (n=93) | 8.12 vs truth 4.8 | -0.01 | 7 | 0 |
| deepseek-v4-pro | 0.02 | 0.18 (n=309) | 44% (33%), 9 decisions | 56% (33%), 9 decisions | 10.9 (n=93) | 11.72 vs truth 4.8 | -0.07 | 0 | 0 |

Spearman against the strict ground truth (positions with at least one resolved playout):

| scorer | rho vs strict truth | n |
|---|---|---|
| heuristic | -0.22 | 190 |
| claude-haiku-5-5 | 0.52 | 190 |
| claude-opus-5-5 | 0.53 | 190 |
| claude-sonnet-5-5 | 0.42 | 190 |
| deepseek-flash | 0.14 | 190 |
| deepseek-v4-pro | 0.18 | 190 |

Spearman between scorers (all positions both have):

| | heuristic | claude-haiku-5-5 | claude-opus-5-5 | claude-sonnet-5-5 | deepseek-flash | deepseek-v4-pro | ground truth |
|---|---|---|---|---|---|---|---|
| heuristic | 1 | -0.12 | -0.01 | 0.18 | 0.14 | 0.02 | 0.24 |
| claude-haiku-5-5 | -0.12 | 1 | 0.46 | 0.46 | 0.44 | 0.23 | 0.30 |
| claude-opus-5-5 | -0.01 | 0.46 | 1 | 0.66 | 0.38 | 0.28 | 0.48 |
| claude-sonnet-5-5 | 0.18 | 0.46 | 0.66 | 1 | 0.46 | 0.36 | 0.47 |
| deepseek-flash | 0.14 | 0.44 | 0.38 | 0.46 | 1 | 0.28 | 0.21 |
| deepseek-v4-pro | 0.02 | 0.23 | 0.28 | 0.36 | 0.28 | 1 | 0.18 |
| ground truth | 0.24 | 0.30 | 0.48 | 0.47 | 0.21 | 0.18 | 1 |

Score histogram (share of positions, 10-point bins):

| scorer | 0-9 | 10-19 | 20-29 | 30-39 | 40-49 | 50-59 | 60-69 | 70-79 | 80-89 | 90-99 |
|---|---|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5 | 1% | 0% | 10% | 11% | 12% | 8% | 30% | 26% | 1% | 0% |
| claude-opus-5-5 | 1% | 1% | 1% | 4% | 6% | 11% | 24% | 28% | 22% | 3% |
| claude-sonnet-5-5 | 0% | 1% | 3% | 11% | 12% | 15% | 25% | 17% | 14% | 2% |
| deepseek-flash | 1% | 0% | 0% | 6% | 27% | 34% | 28% | 4% | 0% | 0% |
| deepseek-v4-pro | 0% | 0% | 2% | 6% | 19% | 24% | 28% | 21% | 0% | 0% |
| ground truth | 17% | 6% | 8% | 8% | 4% | 8% | 11% | 9% | 8% | 20% |

Heuristic scores: min -1.68, median 3.57, max 10.00 (not a probability).
