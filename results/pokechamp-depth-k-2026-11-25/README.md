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

What this says: keep k = 2. Stage 2 (depth 3 against depth 2 with k = 2) ran from the `pokechamp-depth3` branch, whose search is now in `agents/pokechamp/search.py` (#137).

`run.sh <name> <depth> <topk> <matches> [env...]` plays one config. `stage1.sh` started all three runs.

## Stage 2: depth 3 against depth 2 (2026-11-25, $0)

Depth 3 (`search.minimax` with pruning at each level, from this branch) keeps the top 2 actions at every level, and either the 2 worst replies to each (`POKECHAMP_TOPK_REPLIES=2`) or only the worst one (`=1`). The reference is depth 2 with k = 2, the stage 1 winner. All three played Mewtwo side by side, 200 battles each, same settings as stage 1 (`stage2.sh`, 00:07 to 08:44).

| config | wins vs Mewtwo | 95% Wilson | mean / max decision | vs the reference |
|---|---|---|---|---|
| depth 2, k = 2 (reference) | 106/200, 53% | 46–60% | 785 ms / 1,920 ms | — |
| depth 3, 1 reply | **118/200, 59%** | 52–66% | 1,498 ms / 3,944 ms | z = 1.21, p = 0.23 |
| depth 3, 2 replies | 107/200, 54% | 47–60% | 4,178 ms / 13,527 ms | z = 0.10, p = 0.92 |

- **No measured difference.** Depth 3 with 1 reply was 6 points ahead of its concurrent reference, inside the noise of 200 battles.
- **Depth 2, k = 2 across both stages:** 224/400 (56%). Its two runs gave 59% and 53%, so a 6-point gap between same-config runs is ordinary at this size.
- **Speed:** depth 3 with 1 reply costs about 1.9× depth 2. Depth 3 with 2 replies costs 5.3× and gained nothing.
- **Exclusions:** none. There were no timeouts, random moves, exceptions or unplayed battles.
- **Mewtwo's fast-sim fallback:** 0 decisions against the reference, 2 against depth 3 with 1 reply, 5 against depth 3 with 2 replies.

What this says: drop depth 3 with 2 replies. Depth 3 with 1 reply against depth 2, k = 2 is still open. Stage 3 plays more battles of those two side by side.

## Stage 3: confirmation, and λ = 0.5 (2026-11-25, $0)

Depth 3 with 1 reply, the depth 2, k = 2 reference, and the reference with λ = 0.5 (half the worst reply's value, half the mean over replies) played Mewtwo side by side, 300 battles each (`stage3.sh`, 08:47 to 13:06).

| config | wins vs Mewtwo | 95% Wilson | mean / max decision | vs the reference |
|---|---|---|---|---|
| depth 2, k = 2, λ = 1.0 (reference) | 168/300, 56% | 50–62% | 802 ms / 2,146 ms | — |
| depth 3, 1 reply | 151/300, 50% | 45–56% | 1,415 ms / 4,367 ms | z = −1.39, p = 0.16 |
| depth 2, k = 2, λ = 0.5 | 159/300, 53% | 47–59% | 770 ms / 1,864 ms | z = −0.74, p = 0.46 |

- **Depth 3 with 1 reply, stages 2 and 3 together:** 269/500 (54%) against the reference's 274/500 (55%), z = −0.32, p = 0.75. Its stage 2 lead did not hold up.
- **λ = 0.5:** no measured difference from pure worst case.
- **Exclusions:** none. There were no timeouts, random moves, exceptions or unplayed battles.
- **Mewtwo's fast-sim fallback:** 17 decisions against the reference, 8 against λ = 0.5, 0 against depth 3.

## Stage 4: 16 sims per pair against 8 at depth 2 (2026-11-25, $0)

The chosen config (depth 2, k = 2, λ = 1.0) with 16 sims per pair at the first turn, against the same config with 8, side by side, 300 battles each (`stage4.sh`, 13:09 to 16:25).

| sims per pair | wins vs Mewtwo | 95% Wilson | mean / max decision |
|---|---|---|---|
| 16 | 170/300, 57% | 51–62% | 1,085 ms / 4,969 ms |
| 8 (reference) | 151/300, 50% | 45–56% | 801 ms / 2,785 ms |

- **No measured difference:** z = 1.56, p = 0.12. 16 sims were 6 points ahead at about 1.35× the time per decision. At depth 1, 16 sims against 8 was also within noise (`../pokechamp-samples16-2026-11-21/`).
- **Exclusions:** none. There were no timeouts, random moves, exceptions or unplayed battles.
- **Mewtwo's fast-sim fallback:** 48 decisions against the 8-sim reference and 0 against 16 sims. 48 decisions over 300 battles is about 1 in 190 of Mewtwo's moves. A fallback move is weaker, so if anything this favours the 8-sim side.

## Result

Nothing tried beats **depth 2, top 2 actions, 2 worst replies, 8 sims per pair (2 at the second turn), λ = 1.0**, and it is the fastest of the depth-2 and depth-3 configs, at about 0.8 s a decision. Across every run of it against Mewtwo (stages 1–4 and `../pokechamp-depth2-2026-11-21/`), it won 712/1,310 (54%, 95% Wilson 52–57%). That is the config to host. 16 sims per pair is the one change worth another look: it was 6 points ahead in stage 4 (p = 0.12), and it fits the long-timer clock.
