# Value net v0: data audit (#198, step 0)

Every log predates the Mewtwo timing fix (#196). Kept: a win or a loss, tagged clean, not a mirror match.

| source | matchup | battles (log / results / joined) | positions | labeled | clean | fallback | unknown | fallback decisions (battles) | kept battles | kept positions | held out |
|---|---|---|---|---|---|---|---|---|---|---|---|
| arceus-alakazam | Arceus v Alakazam | 1,000 / 1,000 / 1,000 | 54,631 | 1,000 | 1,000 | 0 | 0 | 0 | 1,000 | 54,631 | 100 |
| arceus-mewtwo | Arceus v Mewtwo | 4,000 / 4,000 / 4,000 | 256,924 | 4,000 | 3,652 | 348 | 0 | Mewtwo 7,670 (348) | 3,652 | 235,845 | 365 |
| mewtwo-alakazam | Mewtwo v Alakazam | 1,000 / 1,000 / 1,000 | 53,708 | 1,000 | 999 | 1 | 0 | Mewtwo 1 (1) | 999 | 53,630 | 101 |
| mewtwo-alakazam2 | Mewtwo v Alakazam | 3,000 / 3,000 / 3,000 | 155,527 | 3,000 | 3,000 | 0 | 0 | 0 | 3,000 | 155,527 | 299 |
| mewtwo-rampardos | Mewtwo v Rampardos | 1,000 / 1,000 / 1,000 | 42,219 | 1,000 | 1,000 | 0 | 0 | 0 | 1,000 | 42,219 | 100 |
| mewtwo-self | Mewtwo v Mewtwo (mirror) | 2,000 / 2,000 / 2,000 | 124,295 | 2,000 | 1,997 | 3 | 0 | Mewtwo (both seats) 36 (3) | 0 | 0 | 0 |
| mewtwo-self2 | Mewtwo v Mewtwo (mirror) | 12,000 / 12,000 / 12,000 | 748,129 | 12,000 | 11,855 | 145 | 0 | Mewtwo (both seats) 1,969 (145) | 0 | 0 | 0 |
| **total** |  | 24,000 / 24,000 / 24,000 | 1,435,433 | 24,000 | 23,503 | 497 | 0 | 9,676 | 9,651 | 541,852 | 965 |

## Split by matchup (kept battles)

| matchup | train battles | held-out battles |
|---|---|---|
| Arceus v Alakazam | 900 | 100 |
| Arceus v Mewtwo | 3,287 | 365 |
| Mewtwo v Alakazam | 3,599 | 400 |
| Mewtwo v Rampardos | 900 | 100 |

Drawn battles (no label): 0. Positions where the runner played a random move instead of the agent's (`own` false, kept: the state is still a real position): 6. Battle records with no log: 0. Logged outcome disagreeing with the record: 0.
