# Phase 1: DeepSeek proposes our actions on top of depth 2 (2026-11-24, $0.22)

Phase 1 of the LLM League plan (#43). Both bots use the same search: depth 2, top 2 actions and replies, 8 sims per pair, 2 at the second turn, λ = 1.0. They differ only in who proposes our candidate actions at the root:

- **propose:** DeepSeek (`deepseek-chat`) proposes them (`pokechamp_ablation`, `POKECHAMP_LLM_ROLE=propose`). Inside the search, SearchBot's code proposes (`_root_only`).
- **control:** SearchBot's code proposes them everywhere (`pokechamp_nollm`).

Both played Mewtwo (`v1-search`) side by side, `gen9randombattle`, local Showdown, 60 s clock.

| proposer | wins vs Mewtwo | 95% Wilson | mean / max decision | LLM calls | cost |
|---|---|---|---|---|---|
| DeepSeek | 41/83, 49% | 39–60% | 1,577 ms / 4,288 ms | 2,597 | $0.41 tracked, $0.22 billed |
| SearchBot's code (control) | 52/100, 52% | 42–62% | 755 ms / 2,157 ms | 0 | $0 |

- **No measured difference:** z = −0.35, p = 0.73. This matches the depth-1 result, where the DeepSeek proposer didn't help either (`../pokechamp-ablation-2026-11-20/`).
- **Battle count:** the propose run stopped at 83 of 100. The watchdog stops it when tracked spend reaches $0.45, and the cap was $0.50.
- **Cost:**
  - `arena.llm.PRICES` tracks `deepseek-chat` at $0.30 in / $1.10 out per million tokens, above DeepSeek's off-peak $0.15 / $0.60.
  - So tracked spend ($0.451, including the first try below) overstates the bill. The account balance went from $2.72 to $2.50.
- **Exclusions:** none. There were no timeouts, random moves, exceptions, unplayed battles or LLM fallbacks.
- **Mewtwo's fast-sim fallback:** 0 decisions in either run.
- **First try (`bug-every-node/`):**
  - At depth 2, the search called the proposer once per node, so DeepSeek was asked at every node: 209 calls in one battle, $0.035, about 11 s a decision.
  - It was stopped after that battle. `_root_only` now asks the LLM only at the root, which is what this phase meant to test. `tests/test_pokechamp_depth2.py` covers it.

What this says for the plan: the LLM proposer adds cost and time and no measured strength. Hypothesis: with an exhaustive search over every legal action, a proposer can only remove options, so it has little room to help. Phase 2 (Haiku scoring the final 2 candidates) is the remaining LLM role in the plan.

`run.sh 0.50` started both runs; `run-propose.sh 0.50` reran the propose half after the fix. `watchdog.sh` stopped the propose run near the cap.
