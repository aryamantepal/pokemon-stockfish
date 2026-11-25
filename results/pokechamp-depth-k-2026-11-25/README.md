# Depth and k for the no-LLM PokeChamp search: stage 1, k at depth 2 (2026-11-24/25, $0)

`pokechamp_nollm` (heuristic roles, λ = 1.0, 8 sims per pair, 2 at the second turn) at depth 2, keeping the top k actions and the k worst replies for each. All three played Mewtwo (`v1-search`) side by side, 200 battles each, `gen9randombattle`, local Showdown, 60 s clock (`stage1.sh`, 19:41 on 11-24 to 00:07 on 11-25). Showdown can't seed Random Battles, so the runs had different teams.

| k | wins vs Mewtwo | 95% Wilson | mean / max decision |
|---|---|---|---|
| **2** | **118/200, 59%** | 52–66% | 814 ms / 2,665 ms |
| 3 | 109/200, 55% | 48–61% | 1,427 ms / 5,011 ms |
| 4 | 107/200, 54% | 47–60% | 2,257 ms / 9,612 ms |

- **No measured difference between the three.** k = 2 against k = 3: z = 0.91, p = 0.36. k = 2 against k = 4: z = 1.11, p = 0.27.
- **Speed:** k = 2 is the fastest by a wide margin. Larger k costs about 1.8× and 2.8× the time, with no measured gain.
- **k = 2's result matches the earlier ones.** The depth-2, top-2 runs in `../pokechamp-depth2-2026-11-21/` pooled to 169/310 (55%). With this run: 287/510, 56%.
- **Exclusions:** none. There were no timeouts, random moves, exceptions or unplayed battles.
- **Mewtwo's fast-sim fallback ("too slow"):** 0 decisions against k = 2, 25 against k = 3, 1 against k = 4. 25 decisions over 200 battles is about 1 in 240 of Mewtwo's moves.

What this says: keep k = 2. Stage 2 (depth 3 against depth 2 with k = 2) runs from the `pokechamp-depth3` branch.

`run.sh <name> <depth> <topk> <matches> [env...]` plays one config. `stage1.sh` started all three runs.
