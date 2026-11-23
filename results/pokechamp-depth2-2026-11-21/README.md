# No-LLM search two turns deep vs one (2026-11-21/22, $0)

`pokechamp_nollm` (heuristic roles, λ = 1.0, N = 8 sims per pair at the first turn) against Mewtwo (`v1-search`), `gen9randombattle`, local Showdown, 60 s clock. The three runs started together (`launch.sh`, 14:16 on 2026-11-22). Showdown can't seed Random Battles, so the runs had different teams.

Depth 2 (`search._pruned_values`, `POKECHAMP_DEPTH=2`):
1. Every pair is searched one turn deep, as at depth 1.
2. Our best `top_k` actions are kept, and for each, the `top_k` replies that scored worst for us.
3. Each kept pair's first 2 sims are searched one more turn, with 2 sims per pair (`POKECHAMP_SAMPLES2=2`).

The defaults keep depth 1 unchanged.

| config | wins vs Mewtwo | 95% Wilson | mean / max decision | excluded |
|---|---|---|---|---|
| depth 1 (control) | 75/150, 50% | 42–58% | 322 ms / 1,070 ms | 0 |
| depth 2, top 2 | **67/110, 61%** | 52–70% | 968 ms / 2,886 ms | 0 |
| depth 2, top 3 | 30/65, 46% | 35–58% | 1,609 ms / 5,572 ms | 0 |

- **Battle counts:** the depth-2 runs stopped at 110 and 65 of 150. Their processes ended with the session that launched them. The finished battles are all counted, and none were excluded for timeouts, random moves, exceptions or unplayed battles.
- **Depth 2, top 2 vs the control:** 61% against 50%. The intervals overlap (52–70% and 42–58%), so this is not a measured improvement. It is also above the pooled depth-1 figure of 48% (42–53%, `../pokechamp-samples16-2026-11-21/`).
- **Depth 2, top 3** was no better than depth 1.
- **CPU League clock:** neither depth-2 config fits the 500 ms per decision; both average 1–1.6 s.
- **Mewtwo's fallback to its fast sim:** Mewtwo falls back when its Showdown lookahead runs out of time ("lookahead engine too slow"). That happened on 148 decisions in the control's 150 battles, 32 in top 2's 110 and 0 in top 3's 65. That is about 1 decision a battle or fewer, against roughly 30 decisions per battle, and it was most common in the control, so it does not favour depth 2.

## Confirmation run (2026-11-23)

`launch2.sh` played depth 2 with top 2 and the depth-1 control again, side by side, 200 battles each against Mewtwo (`confirm-*.jsonl`).

| config | this run | 95% Wilson | pooled with the first run | 95% Wilson | mean / max decision |
|---|---|---|---|---|---|
| depth 1 (control) | 86/200, 43% | 36–50% | 161/350, 46% | 41–51% | 292 ms / 1,207 ms |
| depth 2, top 2 | 102/200, 51% | 44–58% | **169/310, 55%** | 49–60% | 776 ms / 2,310 ms |

- **Exclusions:** none in either run. There were no timeouts, random moves, exceptions or unplayed battles.
- **This run alone:** depth 2 was 8 points ahead, but the intervals overlap.
- **Pooled:** depth 2 was 9 points ahead, 55% against 46%. A two-proportion z-test gives z = 2.18, p = 0.03.
  - The pooling mixes two runs played at different times. Within each run, depth 2 was ahead and the two configs ran side by side.
  - This is the first change to the no-LLM search that measurably beat depth 1, but only just.
- **Mewtwo's fast-sim fallback:** 5 decisions against depth 2 and 9 against the control.
- **CPU League clock:** depth 2 still doesn't fit the 500 ms per decision; it averaged 776 ms.

`pilot/` has the 6-battle timing pilots that chose the configs (top 2, 3 and 4).

Tests: `tests/test_pokechamp_depth2.py`. In this worktree the full suite gave 473 passed, 11 skipped, 6 xpassed. The 11 skips are server tests that look for Showdown inside the worktree.
