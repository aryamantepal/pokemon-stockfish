# PokeChamp with the LLM in one role (2026-11-20)

DeepSeek chat (`deepseek-chat`) plays exactly one of PokeChamp's three LLM roles; SearchBot's code (`heuristic_roles`) plays the other two. The search is 8 sims per (ours, theirs) pair, pure worst case (λ = 1.0), depth 1. Opponent: Mewtwo (`v1-search`), local Showdown, `gen9randombattle`, 60 s decision clock. Agent: `agents/pokechamp_ablation`.

| LLM role | Wins (clean battles) | 95% Wilson interval | Mean / max decision | Spent | Per clean battle |
|---|---|---|---|---|---|
| None (no LLM, `results/pokechamp-search-2026-11-20/B8-l1-mewtwo.jsonl`) | 57/100, 57% | 47–66% | 0.33 s / 1.2 s | $0 | $0 |
| Propose our actions | 25/55, 45% | 33–58% | 1.3 s / 23.9 s | $0.30 | $0.005 |
| Predict the opponent's replies | 18/57, 32% | 21–44% | 1.2 s / 23.8 s | $0.37 | $0.006 |
| Score leaves (one call per pair) | 0/15, 0% | 0–20% | 4.4 s / 29.4 s | $3.66 | $0.244 |

Total DeepSeek spend: $4.33 of a $5 cap. Every run had 0 fallback battles, agent exceptions and illegal actions.

**Excluded battles.** The Mac slept on battery during the night; every run paused while it slept.
- `attempt1/`: after a sleep, a decision's LLM call stayed open past the clock (calls then timed out at 120 s), and the harness forfeited each later battle at once while it was still running. Those 73 battles are marked `unplayed` and left out, as are 2 battles with clock timeouts. The agent then got a 20 s call timeout.
- `attempt2/`: the opponent and leaf series stopped when one battle passed the harness's battle time limit during a sleep; `launch2.sh` reran them with a 3-hour limit (attempt 3, the top-level files).
- The table pools the clean battles of all attempts. Same agent and settings in each; only the call timeout and the battle time limit differ.

Per-call LLM logs (`llm-*/`, about 60 MB) are not committed.
