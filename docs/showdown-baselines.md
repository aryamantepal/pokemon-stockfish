# Showdown baselines

Real battles on a local Pokémon Showdown server (the referee), measured 2026-10-15 for #42.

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

No battle crashed or stalled, and every agent shows 0 timeouts, forfeits, illegal actions and agent errors in the tables below (all four are counted by the harness).

### Showdown round-robin: gen9randombattle, 100 battles per pair (1 min)

Win rate of the row agent against the column agent (games won / played).

| | random | max-power | v0-heuristic | v1-search |
|---|---|---|---|---|
| **random** | — | 11% (11/100) | 2% (2/100) | 6% (6/100) |
| **max-power** | 89% (89/100) | — | 10% (10/100) | 19% (19/100) |
| **v0-heuristic** | 98% (98/100) | 90% (90/100) | — | 69% (69/100) |
| **v1-search** | 94% (94/100) | 81% (81/100) | 31% (31/100) | — |

| Agent | Games | Wins | Win rate | Timeouts | Forfeits | Illegal actions | Agent errors |
|---|---|---|---|---|---|---|---|
| random | 300 | 19 | 6.3% | 0 | 0 | 0 | 0 |
| max-power | 300 | 118 | 39.3% | 0 | 0 | 0 | 0 |
| v0-heuristic | 300 | 257 | 85.7% | 0 | 0 | 0 | 0 |
| v1-search | 300 | 206 | 68.7% | 0 | 0 | 0 | 0 |

In `gen9ou` both sides use the same team ([`arena/teams/gen9ou-sample.txt`](../arena/teams/gen9ou-sample.txt)) so that team quality is not a factor. Two things still differ from a clean test of play: team preview is not agent-controlled (poke-env picks a random lead order for both sides), and hidden opponent stats are estimated with Random Battle spreads (84 EVs, neutral nature), which understates fully invested `gen9ou` sets.

### Showdown round-robin: gen9ou, 100 battles per pair (1 min)

Win rate of the row agent against the column agent (games won / played).

| | random | max-power | v0-heuristic | v1-search |
|---|---|---|---|---|
| **random** | — | 10% (10/100) | 1% (1/100) | 3% (3/100) |
| **max-power** | 90% (90/100) | — | 2% (2/100) | 4% (4/100) |
| **v0-heuristic** | 99% (99/100) | 98% (98/100) | — | 58% (58/100) |
| **v1-search** | 97% (97/100) | 96% (96/100) | 42% (42/100) | — |

| Agent | Games | Wins | Win rate | Timeouts | Forfeits | Illegal actions | Agent errors |
|---|---|---|---|---|---|---|---|
| random | 300 | 14 | 4.7% | 0 | 0 | 0 | 0 |
| max-power | 300 | 96 | 32.0% | 0 | 0 | 0 | 0 |
| v0-heuristic | 300 | 255 | 85.0% | 0 | 0 | 0 | 0 |
| v1-search | 300 | 235 | 78.3% | 0 | 0 | 0 | 0 |

### HeuristicBot after the accuracy fix (#44), gen9randombattle, 100 battles per pair

Re-measured 2026-10-19 with the same setup, after HeuristicBot stopped applying move accuracy twice. Only HeuristicBot's pairs were re-run; the other pairs above are unchanged. No timeouts, forfeits, illegal actions or agent errors.

| HeuristicBot vs | Before | After |
|---|---|---|
| random | 98% (98/100) | 97% (97/100) |
| max-power | 90% (90/100) | 88% (88/100) |
| v1-search | 69% (69/100) | 68% (68/100) |
| **Overall** | 85.7% (257/300) | 84.3% (253/300) |

The change is within noise at this sample size. With these pairs, the Random Battle totals are: random 6.7%, max-power 40.0%, v0-heuristic 84.3%, v1-search 69.0%.

## Reading the numbers

- **These are win rates, not Elo.** With four bots and one run each, a ranking model adds little; we can fit Bradley–Terry once more agents exist (see AGENTS.md, Prior Art).
- **Sample size:** at 100 games, a 95% interval on a win rate near 50% is about ±10 points. An earlier run of the same `gen9ou` setup had SearchBot ahead of HeuristicBot 57–43; this one has it behind 42–58. That head-to-head is noise at this sample size.
- **SearchBot (Tier 1) does not beat HeuristicBot (Tier 0) in Random Battles** (31% head-to-head here, 32% in an earlier run). Engine fidelity was the first suspect, but adding priority, crits and status to the fast sim (#68) left it at 26% (52–148, vs 25% before, 200 battles each on another machine). The search is the likelier cause: one sampled rollout per branch, an evaluation that ignores status, and only one turn of lookahead (#44).
- Both sides of every pair use the same agent code as the fast-sim harness; only the referee changed.
