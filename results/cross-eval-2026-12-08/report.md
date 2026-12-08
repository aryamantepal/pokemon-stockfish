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
    "v1-search",
    "agents/arceus_cpu/agent.py",
    "agents/tinypolicy/agent.py"
  ],
  "git_sha": "341d54e4241d1ee6e434b03b6d580797fa8fe901",
  "dirty": false,
  "showdown_sha": "3a766f2cfb5e51c1e428cfe87d0dba91a8f01640",
  "showdown_dirty": false,
  "format": "gen9randombattle",
  "decision_seconds": 0.5,
  "agent_deadlines": {
    "random": 0.5,
    "max-power": 0.5,
    "v0-heuristic": 0.5,
    "v1-search": 0.5,
    "agents/arceus_cpu/agent.py": 0.5,
    "agents/tinypolicy/agent.py": 0.5
  },
  "watchdog_seconds": 600,
  "model": null,
  "temperature": null,
  "token_cap": 0,
  "spend_cap_usd": 0,
  "search_engine": "automatic Showdown lookahead with fast-sim fallback",
  "seed": 100,
  "seed_scope": "pair ordering only; Showdown teams/rolls and agent RNG are not seeded",
  "fit_per_directed_pair": 15,
  "held_out_per_directed_pair": 5,
  "stalled_battles": 0,
  "agent_decisions": {
    "random": 5961,
    "max-power": 5203,
    "v0-heuristic": 5183,
    "v1-search": 4761,
    "agents/arceus_cpu/agent.py": 5059,
    "agents/tinypolicy/agent.py": 5198
  },
  "agent_timeouts": {
    "random": 0,
    "max-power": 0,
    "v0-heuristic": 0,
    "v1-search": 5,
    "agents/arceus_cpu/agent.py": 94,
    "agents/tinypolicy/agent.py": 0
  },
  "agent_fallbacks": {
    "random": 0,
    "max-power": 0,
    "v0-heuristic": 0,
    "v1-search": 910,
    "agents/arceus_cpu/agent.py": 0,
    "agents/tinypolicy/agent.py": 0
  }
}
```

| Agent | Internal rating |
|---|---|
| random | 434.2 |
| max-power | 802.7 |
| v0-heuristic | 1135.4 |
| v1-search | 1361.9 |
| agents/arceus_cpu/agent.py | 1270.5 |
| agents/tinypolicy/agent.py | 995.3 |

## fit win-rate matrix

| Row vs column | random | max-power | v0-heuristic | v1-search | agents/arceus_cpu/agent.py | agents/tinypolicy/agent.py |
|---|---|---|---|---|---|---|
| random | — | 6.7% [1.8, 21.3] (n=30) | 0.0% [0.0, 11.4] (n=30) | 0.0% [0.0, 11.4] (n=30) | 0.0% [0.0, 11.4] (n=30) | 0.0% [0.0, 11.4] (n=30) |
| max-power | 93.3% [78.7, 98.2] (n=30) | — | 13.3% [5.3, 29.7] (n=30) | 0.0% [0.0, 11.4] (n=30) | 3.3% [0.6, 16.7] (n=30) | 23.3% [11.8, 40.9] (n=30) |
| v0-heuristic | 100.0% [88.6, 100.0] (n=30) | 86.7% [70.3, 94.7] (n=30) | — | 26.7% [14.2, 44.4] (n=30) | 30.0% [16.7, 47.9] (n=30) | 66.7% [48.8, 80.8] (n=30) |
| v1-search | 100.0% [88.6, 100.0] (n=30) | 100.0% [88.6, 100.0] (n=30) | 73.3% [55.6, 85.8] (n=30) | — | 70.0% [52.1, 83.3] (n=30) | 90.0% [74.4, 96.5] (n=30) |
| agents/arceus_cpu/agent.py | 100.0% [88.6, 100.0] (n=30) | 96.7% [83.3, 99.4] (n=30) | 70.0% [52.1, 83.3] (n=30) | 30.0% [16.7, 47.9] (n=30) | — | 90.0% [74.4, 96.5] (n=30) |
| agents/tinypolicy/agent.py | 100.0% [88.6, 100.0] (n=30) | 76.7% [59.1, 88.2] (n=30) | 33.3% [19.2, 51.2] (n=30) | 10.0% [3.5, 25.6] (n=30) | 10.0% [3.5, 25.6] (n=30) | — |

## held-out win-rate matrix

| Row vs column | random | max-power | v0-heuristic | v1-search | agents/arceus_cpu/agent.py | agents/tinypolicy/agent.py |
|---|---|---|---|---|---|---|
| random | — | 10.0% [1.8, 40.4] (n=10) | 0.0% [0.0, 27.8] (n=10) | 0.0% [0.0, 27.8] (n=10) | 20.0% [5.7, 51.0] (n=10) | 10.0% [1.8, 40.4] (n=10) |
| max-power | 90.0% [59.6, 98.2] (n=10) | — | 0.0% [0.0, 27.8] (n=10) | 0.0% [0.0, 27.8] (n=10) | 10.0% [1.8, 40.4] (n=10) | 20.0% [5.7, 51.0] (n=10) |
| v0-heuristic | 100.0% [72.2, 100.0] (n=10) | 100.0% [72.2, 100.0] (n=10) | — | 40.0% [16.8, 68.7] (n=10) | 20.0% [5.7, 51.0] (n=10) | 50.0% [23.7, 76.3] (n=10) |
| v1-search | 100.0% [72.2, 100.0] (n=10) | 100.0% [72.2, 100.0] (n=10) | 60.0% [31.3, 83.2] (n=10) | — | 70.0% [39.7, 89.2] (n=10) | 80.0% [49.0, 94.3] (n=10) |
| agents/arceus_cpu/agent.py | 80.0% [49.0, 94.3] (n=10) | 90.0% [59.6, 98.2] (n=10) | 80.0% [49.0, 94.3] (n=10) | 30.0% [10.8, 60.3] (n=10) | — | 80.0% [49.0, 94.3] (n=10) |
| agents/tinypolicy/agent.py | 90.0% [59.6, 98.2] (n=10) | 80.0% [49.0, 94.3] (n=10) | 50.0% [23.7, 76.3] (n=10) | 20.0% [5.7, 51.0] (n=10) | 20.0% [5.7, 51.0] (n=10) | — |

## Held-out calibration

| Pair | Frozen predicted score | Observed score | Games |
|---|---|---|---|
| random vs max-power | 0.107 | 0.100 | 10 |
| random vs v0-heuristic | 0.017 | 0.000 | 10 |
| random vs v1-search | 0.005 | 0.000 | 10 |
| random vs agents/arceus_cpu/agent.py | 0.008 | 0.200 | 10 |
| random vs agents/tinypolicy/agent.py | 0.038 | 0.100 | 10 |
| max-power vs v0-heuristic | 0.128 | 0.000 | 10 |
| max-power vs v1-search | 0.038 | 0.000 | 10 |
| max-power vs agents/arceus_cpu/agent.py | 0.063 | 0.100 | 10 |
| max-power vs agents/tinypolicy/agent.py | 0.248 | 0.200 | 10 |
| v0-heuristic vs v1-search | 0.213 | 0.400 | 10 |
| v0-heuristic vs agents/arceus_cpu/agent.py | 0.315 | 0.200 | 10 |
| v0-heuristic vs agents/tinypolicy/agent.py | 0.691 | 0.500 | 10 |
| v1-search vs agents/arceus_cpu/agent.py | 0.629 | 0.700 | 10 |
| v1-search vs agents/tinypolicy/agent.py | 0.892 | 0.800 | 10 |
| agents/arceus_cpu/agent.py vs agents/tinypolicy/agent.py | 0.830 | 0.800 | 10 |

## Loss accounting (all games)

| Agent | Decision misses | Forfeit losses | Other play losses | Deadline | Decisions | Miss rate | Fallbacks |
|---|---|---|---|---|---|---|---|
| random | 0 | 0 | 194 | 0.5 s | 5961 | 0.00% | 0 |
| max-power | 0 | 0 | 148 | 0.5 s | 5203 | 0.00% | 0 |
| v0-heuristic | 0 | 0 | 76 | 0.5 s | 5183 | 0.00% | 0 |
| v1-search | 5 | 0 | 29 | 0.5 s | 4761 | 0.11% | 910 |
| agents/arceus_cpu/agent.py | 94 | 2 | 46 | 0.5 s | 5059 | 1.86% | 0 |
| agents/tinypolicy/agent.py | 0 | 0 | 105 | 0.5 s | 5198 | 0.00% | 0 |

Held-out games are a later reserved block and never enter the fit. No timeout losses are removed.
Every agent in the pool runs under the same decision deadline; lookahead fallbacks to the fast sim are counted above.
Wall-clock watchdog stalls stop the run and are recorded separately; they are not fabricated wins.
See battles.jsonl and replays/ for battle IDs and protocol evidence; ratings.csv contains cumulative fit snapshots.
