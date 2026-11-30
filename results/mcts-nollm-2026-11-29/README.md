# MCTS with no LLM against Arceus (2026-11-29, $0)

## Question

Does Monte Carlo tree search, with double progressive widening (DPW) and decoupled UCT at simultaneous-move nodes, beat Arceus's depth-2 pruned minimax at the same clock? Both use the same engine (Showdown's simulator) and the same three roles: every legal action of ours, every reply of theirs, and `SearchBot.evaluate_state` for a leaf. Neither makes an LLM call. Only the search differs.

## Verdict

No measured difference. MCTS won 95 of 198 fresh battles against Arceus (48.0%, Wilson 95% 41% to 55%), both on the 10 s clock with an 8,000 ms budget for MCTS. At 400 ms on the CPU League clock it won 105 of 200 against Mewtwo (52.5%, 46% to 59%), where Arceus wins 54%. MCTS does not beat Arceus, and these runs cannot show it is worse. Machine load cut MCTS's search in the confirm tier (see Confounds), so the head-to-head figure probably understates MCTS on a quiet machine. I did not measure that.

## Prediction (written before the A/B runs)

- MCTS against Arceus, both on the 10 s clock, MCTS budget 8,000 ms: **48%**, inside 40% to 56%. The likeliest verdict is no measured difference. MCTS runs about 10 times as many engine steps as Arceus, which helps it. Arceus's worst-reply value is a good rule against a heuristic opponent and MCTS's visit count is not, which helps Arceus. I do not know which wins.
- MCTS at 400 ms on the 500 ms CPU League clock against Mewtwo (`v1-search`): **52%**, inside 42% to 62%. Arceus wins 54% against Mewtwo with a 10 s clock. At 400 ms MCTS has a few hundred iterations for 50 to 100 joint actions at the root, so I expect it below Arceus.

Both predictions held (48.0% and 52.5%).

Before these runs I played about 70 battles against Mewtwo at 400 ms to find bugs. That found one: the evaluation counts only the opponent's revealed Pokémon, so it sits near +10 for every early position, and a plain tanh squash made all actions look equal (3 of 16 wins). Leaf scores are now measured from the root's score, and `UCB_C` and `SCORE_SCALE` moved once, from 1.0 and 3.0 to 0.5 and 2.0, before any run reported here. After that fix the 30-battle check won 16. No other tuning was done.

## The agent

`agents/mcts_nollm/{agent.py,search.py}`. One tree per decision:

- Every node is simultaneous-move. Each side picks its own action by UCB over its own statistics: we maximise our mean value, the opponent maximises the negative of it (decoupled UCT, `UCB_C = 0.5`). There is no min over replies.
- Chance comes from the engine, which draws fresh damage rolls, crits and misses on each step. Each joint action keeps at most `ceil(K * n ** ALPHA)` distinct outcomes after `n` visits (`K = 1`, `ALPHA = 0.5`). Below the limit a visit steps the engine and adds an outcome. At the limit it revisits the least visited one. The opponent's hidden set is drawn once per decision, as Arceus does.
- A new outcome is scored by `SearchBot.evaluate_state` minus its value at the root, through `tanh(x / 2)`. A won battle is +1, a lost one -1. A node 2 turns below the root is a leaf. A forced switch below the root is not a turn and costs no depth.
- The loop runs until `MCTS_BUDGET_MS` (default 8000) from the call to `choose_action`, and does not start an iteration that the slowest one so far says would end after the deadline. The move is the most visited root action. Per decision, tie breaks and the engine's generator are seeded from the turn number.
- A forced switch at the root is `SearchBot`'s. Terastallization is Arceus's: Tera moves are ordinary legal actions with no extra cost.
- The agent makes no LLM or network call. `tests/test_mcts_nollm.py` patches `LLMClient` and `urllib.request.urlopen` to fail.

## Setup

- Commit: this branch (`mcts-nollm`) on top of d5fb890. Apple M5, 10 cores, shared with other sessions. `LANGFUSE_HOST=` empty. `SHOWDOWN_DIR` pointed at the main checkout's Showdown build.
- Head to head (`vs-arceus-screen/`, `vs-arceus-confirm/`): `ARCEUS_SIM_WORKERS=1 MCTS_BUDGET_MS=8000 python -m arena.run --challenger agents/mcts_nollm/agent.py --benchmark v2-pokechamp --engine local --workers 4 --timeout 10 --matches N --results-jsonl ...`. MCTS is the challenger, so wins are MCTS wins. This is the local runner `arena.ab` uses for its screen tier. I did not use `arena.ab` itself because it compares two configs against one common opponent, and the question is MCTS against Arceus directly. The two tiers follow its rule: 100 screen battles, then fresh confirm battles, and the verdict uses the confirm tier alone. The confirm tier asked for 200 battles and 198 finished (2 were dropped at the runner's 600 s limit, see below).
- CPU League check (`cpu-vs-mewtwo/`): `MCTS_BUDGET_MS=400 python -m arena.run --challenger agents/mcts_nollm/agent.py --benchmark v1-search --engine local --workers 3 --timeout 0.5 --matches 200`.
- `summarize.py DIR` prints the numbers below from `DIR/battles.jsonl` and `DIR/decisions.jsonl`. `run.out` is the runner's output.

## Results

| run | MCTS wins | win rate (Wilson 95%) | MCTS timeouts | opponent timeouts | MCTS decision mean / max | search iterations mean / median |
|---|---|---|---|---|---|---|
| screen, vs Arceus, 10 s clock | 56/100 | 56% (46% to 65%) | 3 | 0 | 7,146 ms / 10,352 ms | 15,611 / 4,601 |
| **confirm**, vs Arceus, 10 s clock | **95/198** | **48.0% (41% to 55%)** | 0 | 13 | 6,919 ms / 8,094 ms | 9,214 / 1,165 |
| CPU League, vs Mewtwo, 500 ms clock | 105/200 | 52.5% (46% to 59%) | 0 | 0 | 366 ms / 452 ms | 530 / 249 |
| CPU League, before the timeout fix | 98/200 | 49.0% (42% to 56%) | 0 | 0 | 374 ms / 486 ms | 545 / 268 |

The screen run was 56%, which is within noise of 50% (its interval is 19 points wide) and of the confirm tier. It advanced because nothing in it was clearly worse. The two runs on the CPU League are the same agent before and after the timeout fix below, on different battles; the second is the one that counts. Neither had fast-sim fallbacks on MCTS's side. Mewtwo fell back to the fast sim in 14 and 12 of its decisions under load.

Arceus against Mewtwo, for scale: 54% over 1,310 battles on a 60 s clock (`AGENTS.md`). MCTS at 400 ms is 52.5% against the same opponent with a 125 times shorter clock. Different battles, and the intervals overlap.

## Timeouts, and the fix

The Arceus screen had 3 MCTS decisions over the 10 s clock (battles 7, 42 and 79), each followed by a random move. The longest search took 10.3 s on an 8 s budget. I stopped the confirm tier and found the cause before running it again.

- The loop checked the clock between iterations, but one iteration was never the problem. The slowest iteration was 125 to 470 ms.
- The cause was the cyclic garbage collector. A tree of 25,000 to 37,000 iterations holds hundreds of thousands of objects, and a full collection over it takes seconds on a loaded machine. On the fast sim, with the collector on, a 200,000-iteration search showed pauses of 73 and 137 ms. With it off, the worst iteration was 2.7 ms.
- Switching it off for the loop only was not enough. The first allocation after switching it back on ran the full collection over the tree, which was still alive, and a decision took 10.2 s. Freeing the tree took about a second on its own under load.

The fix (`agents/mcts_nollm/agent.py`): the collector is off from the start of a search until the tree is freed. The agent keeps the tree and frees it at the start of its next decision (or `reset`, or `close`), then collects over the small heap and turns the collector back on. That cost comes out of the next decision's budget, because the search deadline is counted from the call to `choose_action`. The tree has no reference cycles, so refcounting frees it (a test of that: 0 unreachable objects after dropping a 72,000-iteration tree). The loop also refuses to start an iteration that the slowest so far would end after the deadline. Decisions now log `slowest_iteration_ms`.

After the fix the longest decision was 8,094 ms in the confirm tier (5,940 searches) and 452 ms on the 400 ms run (5,760 searches), with load averages up to 85. The remaining overshoot past the budget is up to 94 ms. Tests: `test_the_garbage_collector_is_off_for_the_decision_and_back_on_after`, `test_the_next_decision_frees_the_last_tree_...`, `test_does_not_start_an_iteration_the_slowest_one_says_would_overrun`.

The 400 ms run had no timeouts before or after, and the same fix applies to it. Its trees are small (a median of 249 iterations), so it never had the problem.

## Confounds

- **Load.** Other sessions kept the machine busy (load average 8 to 85; the confirm tier ran through a stretch at 40 to 85). MCTS's strength depends on wall-clock CPU, because its budget is time. Arceus's depends on its fixed workload. In the confirm tier the median search had 1,165 iterations against 4,601 in the screen, and a third of the decisions, in the quietest stretch, had a median of 5,545. The confirm result is therefore MCTS with less search than the 8 s budget gives on a quiet machine. I did not wait for a quiet machine, as asked, and did not run an iteration-matched comparison.
- **Arceus timeouts.** In the confirm tier Arceus exceeded its 10 s clock 13 times in 12 battles, including turn 1 of three battles at the start of the run, and 2 more battles were dropped at the runner's 600 s limit. A random move for Arceus helps MCTS. Without the 12 battles with an Arceus timeout, MCTS won 90 of 186 (48.4%, 41% to 56%), so it does not change the reading. The screen had none.
- **The screen ran the code before the timeout fix**, with 3 MCTS random moves in 100 battles. The confirm tier and the final CPU run ran the final code.
- **One hidden set per decision.** Both agents draw the opponent's unrevealed set once per decision (`opponent_view`). MCTS could resample it between iterations at no cost and Arceus could not; I did not try.
- Win rates are over random battles with random teams. 200 battles give an interval of about 14 points, so a 5-point edge in either direction is out of reach.

## Reading

MCTS with DPW and decoupled UCT matches Arceus's pruned minimax within what 198 battles can see, with the same leaf evaluation, and it did so with fewer iterations than its budget allows. It is not a reason to replace Arceus. If it is worth pursuing, the next run is iteration-matched on a quiet machine (for example 10,000 iterations a decision against Arceus), with the opponent's set resampled across iterations, since that is the one place MCTS can use information Arceus cannot. The tuning left on the table is the exploration constant and the score scale.

## Files

- `summarize.py`: prints the table figures from a run folder.
- `vs-arceus-screen/`, `vs-arceus-confirm/`, `cpu-vs-mewtwo/`: per-battle JSONL, per-decision JSONL and the runner's output. `cpu-vs-mewtwo-before-gc-fix/` is the CPU run before the timeout fix.

Tests: `tests/test_mcts_nollm.py` (19 tests: legal action, KO found, budget respected on the wall clock and on an injected clock, no LLM or network call, forced switch at the root and inside the tree, determinism, DPW limit, depth cap, visit counts, settings, engine fallback, collector state, path loading). The full suite with Showdown installed: 674 passed, 16 skipped. Without it: 616 passed, 74 skipped.
