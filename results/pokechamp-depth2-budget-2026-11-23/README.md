# Depth 2 under the CPU League's 500 ms clock (2026-11-23, $0)

`pokechamp_nollm` (heuristic roles, λ = 1.0, 8 sims per pair, 2 at the second turn) against Mewtwo (`v1-search`), `gen9randombattle`, local Showdown, with the 500 ms clock enforced (`--timeout 0.5`). The two runs started together (`launch.sh`, 20:43–21:32). Showdown can't seed Random Battles, so the runs had different teams.

`POKECHAMP_BUDGET_MS=400` makes depth 2 an anytime search (`search._pruned_values` with `Roles.budget`):
1. Depth 1 runs first, as usual.
2. The kept pairs get their second turn, best action first, until all are done or the budget runs out.
3. If the budget runs out, the depth-1 best action is played, because depth-1 and depth-2 values can't be compared.

`POKECHAMP_DECISION_LOG` records each decision's time and whether depth 2 finished.

| config | wins, all battles | wins, clean battles | 95% Wilson (clean) | excluded | median / p99 decision |
|---|---|---|---|---|---|
| depth 2, top 2, 400 ms budget | 83/200, 42% | 73/161, 45% | 38–53% | 39 | 418 ms / 520 ms |
| depth 1 (control) | 75/200, 38% | 62/147, 42% | 34–50% | 53 | 311 ms / 523 ms |

- **Depth 2 finished on 662 of 6,663 decisions (10%).** On the other 90% the budgeted agent played its depth-1 move. So this run mostly measures depth 1, and the two configs are within noise (z = 0.56, p = 0.58 on clean battles).
- **Exclusions:** a battle is excluded if any decision missed the clock (the harness then plays a random move). Both configs missed it on under 2% of decisions: 104 of 6,663 for depth 2 (1.6%), 114 of 6,595 for depth 1 (1.7%). No exceptions or unplayed battles. Hypothesis: the misses come from two runs sharing the CPU, since even depth 1 has a p99 of 523 ms here.
- **Mewtwo's fast-sim fallback:** 0 decisions in either run.

What this says: with a 500 ms clock on this machine, there isn't time for a second turn. The measured gain from depth 2 (55% against 46%, `../pokechamp-depth2-2026-11-21/`) needs about 1 s per decision. That fits the LLM League's long clock, not the CPU League's.

`pilot/` has the 6-battle pilots for budgets of 0 and 400 ms. Tests: `tests/test_pokechamp_depth2.py` (budget tests use a fake clock). Full suite: 478 passed, 11 skipped, 6 xpassed.
