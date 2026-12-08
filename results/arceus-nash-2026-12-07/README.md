# Arceus with a Nash root: no measured gain (#175)

Arceus picks the action whose worst reply is best (λ = 1.0). That plays each turn as if the opponent moved second and saw our choice. `ArceusNash` (`agents/arceus_nash/agent.py`, solver in `agents/arceus/nash.py`) instead solves the root payoff matrix as a simultaneous-move game and plays from the Nash mixed strategy. The payoffs are the same simulations Arceus already runs. `agents/pokechamp/` is unchanged.

None of the variants beat today's Arceus. `ArceusNash` stays behind its environment flags, and Arceus is unchanged.

## Variants

- `depth2` / `argmax`: rank actions by their weight in the depth-1 Nash strategy, keep the top 2 against the union of each one's 2 worst replies, search every cell one more turn (2 sims), solve that submatrix and play its most-weighted action.
- `depth2` / `sample`: the same, but draw the action from the mixed strategy.
- `depth1` / `argmax`: solve the full depth-1 matrix (8 sims per pair) and stop there.

The solver is an exact simplex over the matrix game, with no scipy dependency (`tests/test_arceus_nash.py`: matching pennies, rock-paper-scissors, dominated rows, 200 random games checked against the guaranteed value).

## Results

300 battles per arm against Mewtwo (`v1-search`), `--engine local`, seed 175000, so every arm played the same teams and rolls; `--timeout 10`, 1 worker per arm, `LANGFUSE_HOST=` empty. Paired with `arena.paired` against the control (Arceus, `v2-pokechamp`).

| Arm | Wins | Diff vs Arceus (95%) | McNemar p | Mean decision | Slowest decision |
|---|---|---|---|---|---|
| Arceus (control) | 144/300 (48.0%) | | | 419 ms | 1,248 ms |
| `depth2` / `argmax` | 150/300 (50.0%) | +2.0 (−5.4 to +9.4) | 0.66 | 488 ms | 2,087 ms |
| `depth2` / `sample` | 139/300 (46.3%) | −1.7 (−9.1 to +5.8) | 0.73 | 451 ms | 1,941 ms |
| `depth1` / `argmax` | 117/300 (39.0%) | −9.0 (−16.5 to −1.5) | 0.024 | 150 ms | 789 ms |

No arm had a timeout, fallback or exception.

- The two depth-2 arms are within noise of Arceus.
- `depth1` is worse, but it searches one turn where Arceus searches two, so this mostly measures depth, not the Nash root. It does show that a one-turn Nash solve does not make up for the second turn.
- `depth2` is about 70 ms slower on average and its slowest decision is about 2 s, inside Arceus's 10 s clock but not the CPU League's 500 ms.

## Conditions

Batch 1 (control and `depth2`/`argmax`, run together) ran 03:36–05:00 with the load average at about 6–9. Batch 2 (`depth2`/`sample` and `depth1`/`argmax`) ran 05:02–06:20 at about 11–13, from other work on the machine. Arceus's search is fixed in simulations, but Mewtwo's is a 250 ms time budget, so the batch 2 opponent may have been slightly weaker than the control's. That would favour the batch 2 arms, which still did not beat the control.

## Not tried

Double Oracle over replies the pruning drops, and a Nash root for Mewtwo (items 4 and 5 of #175).

## Reproduce

`bash results/arceus-nash-2026-12-07/run.sh 1` then `run.sh 2`; then `PYTHONPATH=$PWD python -m arena.paired results/arceus-nash-2026-12-07/<arm>.jsonl results/arceus-nash-2026-12-07/control.jsonl`.
