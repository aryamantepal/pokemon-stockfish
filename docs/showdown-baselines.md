# Showdown baselines

Real battles on a local Pokémon Showdown server (the referee), measured 2026-10-14 for #42.

- **Server:** `smogon/pokemon-showdown` at commit `3a766f2cfb` (pinned in `scripts/setup_showdown.sh`), started with `--no-security`.
- **Clients:** `poke-env` 0.16.1. Every agent gets a 500 ms hard deadline per decision; three consecutive misses forfeit the battle (same policy as the fast sim's `TimedAgentWrapper`).
- **Schedule:** one battle at a time, so no agent competes with another for CPU.
- **Reproduce:**

  ```bash
  scripts/setup_showdown.sh
  (cd .showdown && node pokemon-showdown start --no-security)   # in another terminal
  python -m arena.round_robin --matches 100
  python -m arena.round_robin --matches 100 --format gen9ou --team arena/teams/gen9ou-sample.txt
  ```

No battle crashed, hung, timed out or forfeited, and no agent picked an illegal action, in either run.

### Showdown round-robin: gen9randombattle, 100 battles per pair (1 min)

Win rate of the row agent against the column agent (games won / played).

| | random | max-power | v0-heuristic | v1-search |
|---|---|---|---|---|
| **random** | — | 8% (8/100) | 3% (3/100) | 5% (5/100) |
| **max-power** | 92% (92/100) | — | 12% (12/100) | 27% (27/100) |
| **v0-heuristic** | 97% (97/100) | 88% (88/100) | — | 68% (68/100) |
| **v1-search** | 95% (95/100) | 73% (73/100) | 32% (32/100) | — |

| Agent | Games | Wins | Win rate | Timeouts | Forfeits |
|---|---|---|---|---|---|
| random | 300 | 16 | 5.3% | 0 | 0 |
| max-power | 300 | 131 | 43.7% | 0 | 0 |
| v0-heuristic | 300 | 253 | 84.3% | 0 | 0 |
| v1-search | 300 | 200 | 66.7% | 0 | 0 |

In `gen9ou` both sides use the same team ([`arena/teams/gen9ou-sample.txt`](../arena/teams/gen9ou-sample.txt)), so the format isolates decision-making from team quality.

### Showdown round-robin: gen9ou, 100 battles per pair (1 min)

Win rate of the row agent against the column agent (games won / played).

| | random | max-power | v0-heuristic | v1-search |
|---|---|---|---|---|
| **random** | — | 7% (7/100) | 0% (0/100) | 3% (3/100) |
| **max-power** | 93% (93/100) | — | 2% (2/100) | 5% (5/100) |
| **v0-heuristic** | 100% (100/100) | 98% (98/100) | — | 43% (43/100) |
| **v1-search** | 97% (97/100) | 95% (95/100) | 57% (57/100) | — |

| Agent | Games | Wins | Win rate | Timeouts | Forfeits |
|---|---|---|---|---|---|
| random | 300 | 10 | 3.3% | 0 | 0 |
| max-power | 300 | 100 | 33.3% | 0 | 0 |
| v0-heuristic | 300 | 241 | 80.3% | 0 | 0 |
| v1-search | 300 | 249 | 83.0% | 0 | 0 |

## Reading the numbers

- **These are win rates, not Elo.** With four bots and one run each, a ranking model adds little; we can fit Bradley–Terry once more agents exist (see AGENTS.md, Prior Art).
- **Sample size:** at 100 games, a 95% interval on a win rate near 50% is about ±10 points. So HeuristicBot's 68% over SearchBot in Random Battles is clearly above a coin flip, but SearchBot's 57% in `gen9ou` is within noise.
- **SearchBot (Tier 1) does not beat HeuristicBot (Tier 0) in Random Battles** (32% head-to-head), and only edges it in the mirror `gen9ou` setup (57%, not significant). A likely cause, not yet confirmed: its lookahead runs on our fast sim, which has no abilities, most items, status moves, priority or hazards, so it can misjudge positions that the real rules decide. Checking this is part of the engine-fidelity work in #44.
- Both sides of every pair use the same agent code as the fast-sim harness; only the referee changed.
