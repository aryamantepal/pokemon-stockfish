# internal-cross-eval

Internal pool ratings, not official Showdown ladder Elo or human percentiles.
Bradley–Terry full-history MAP; unit Gaussian prior; mean 1000. Draws count as half wins in the fit.
Win rates below count only wins; brackets are 95% Wilson intervals.

```json
{
  "agents": [
    "random",
    "max-power",
    "v0-heuristic",
    "v1-search"
  ],
  "git_sha": "9b0296c80aafc9d083d7dce2bcd1ae03fbb1e875",
  "dirty": false,
  "showdown_sha": "3a766f2cfb5e51c1e428cfe87d0dba91a8f01640",
  "showdown_dirty": false,
  "format": "gen9randombattle",
  "decision_seconds": 0.5,
  "watchdog_seconds": 600,
  "model": null,
  "temperature": null,
  "token_cap": 0,
  "spend_cap_usd": 0,
  "search_engine": "automatic Showdown lookahead with fast-sim fallback",
  "seed": 100,
  "seed_scope": "pair ordering only; Showdown teams/rolls and agent RNG are not seeded",
  "fit_per_directed_pair": 25,
  "held_out_per_directed_pair": 5,
  "stalled_battles": 0
}
```

| Agent | Internal rating |
|---|---|
| random | 461.9 |
| max-power | 924.7 |
| v0-heuristic | 1230.0 |
| v1-search | 1383.3 |

## fit win-rate matrix

| Row vs column | random | max-power | v0-heuristic | v1-search |
|---|---|---|---|---|
| random | — | 0.0% [0.0, 7.1] (n=50) | 0.0% [0.0, 7.1] (n=50) | 2.0% [0.4, 10.5] (n=50) |
| max-power | 100.0% [92.9, 100.0] (n=50) | — | 10.0% [4.3, 21.4] (n=50) | 4.0% [1.1, 13.5] (n=50) |
| v0-heuristic | 100.0% [92.9, 100.0] (n=50) | 90.0% [78.6, 95.7] (n=50) | — | 26.0% [15.9, 39.6] (n=50) |
| v1-search | 98.0% [89.5, 99.6] (n=50) | 96.0% [86.5, 98.9] (n=50) | 74.0% [60.4, 84.1] (n=50) | — |

## held-out win-rate matrix

| Row vs column | random | max-power | v0-heuristic | v1-search |
|---|---|---|---|---|
| random | — | 20.0% [5.7, 51.0] (n=10) | 0.0% [0.0, 27.8] (n=10) | 0.0% [0.0, 27.8] (n=10) |
| max-power | 80.0% [49.0, 94.3] (n=10) | — | 0.0% [0.0, 27.8] (n=10) | 0.0% [0.0, 27.8] (n=10) |
| v0-heuristic | 100.0% [72.2, 100.0] (n=10) | 100.0% [72.2, 100.0] (n=10) | — | 10.0% [1.8, 40.4] (n=10) |
| v1-search | 100.0% [72.2, 100.0] (n=10) | 100.0% [72.2, 100.0] (n=10) | 90.0% [59.6, 98.2] (n=10) | — |

## Held-out calibration

| Pair | Frozen predicted score | Observed score | Games |
|---|---|---|---|
| random vs max-power | 0.065 | 0.200 | 10 |
| random vs v0-heuristic | 0.012 | 0.000 | 10 |
| random vs v1-search | 0.005 | 0.000 | 10 |
| max-power vs v0-heuristic | 0.147 | 0.000 | 10 |
| max-power vs v1-search | 0.067 | 0.000 | 10 |
| v0-heuristic vs v1-search | 0.293 | 0.100 | 10 |

## Loss accounting (all games)

| Agent | Decision misses | Forfeit losses | Other play losses |
|---|---|---|---|
| random | 0 | 0 | 177 |
| max-power | 0 | 0 | 115 |
| v0-heuristic | 0 | 0 | 51 |
| v1-search | 0 | 0 | 17 |

Held-out games are a later reserved block and never enter the fit. No timeout losses are removed.
Wall-clock watchdog stalls stop the run and are recorded separately; they are not fabricated wins.
See battles.jsonl and replays/ for battle IDs and protocol evidence; ratings.csv contains cumulative fit snapshots.
