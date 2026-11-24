# PokeChamp leaf scoring with stronger LLMs (2026-11-20)

The LLM scores leaf positions only (one call per (ours, theirs) pair); SearchBot's code (`heuristic_roles`) proposes our actions and predicts the opponent's. The search is 8 sims per pair, pure worst case (λ = 1.0), depth 1. Opponent: Mewtwo (`v1-search`), local Showdown, `gen9randombattle`, 60 s decision clock, 20 s LLM call timeout. Agent: `agents/pokechamp_ablation` with `POKECHAMP_LLM_ROLE=leaf`.

| Leaf scorer (exact model id) | Wins (clean battles) | 95% Wilson interval | Tokens per battle (in / out) | Calls per battle | Cost per battle | Mean / max decision |
|---|---|---|---|---|---|---|
| None, SearchBot's evaluation (`results/pokechamp-search-2026-11-20/B8-l1-mewtwo.jsonl`) | 57/100, 57% | 47–66% | — | — | $0 | 0.33 s / 1.2 s |
| `deepseek-chat` (DeepSeek Flash; `results/pokechamp-ablation-2026-11-20`) | 0/15, 0% | 0–20% | — | 1,211 | $0.244 | 4.4 s / 29.4 s |
| `deepseek-v4-pro`, thinking off | 1/8, 12.5% | 2–47% | 626,812 / 1,131 | 1,034 | $0.416 | 4.8 s / 25.3 s |
| OpenAI | not run: no `OPENAI_API_KEY` | | | | | |
| Claude | not run yet: key to come | | | | | |

**deepseek-v4-pro.** 8 battles, 9,658 calls: 0 call errors, 0 fallback battles, 0 agent exceptions, 0 clock timeouts. The harness's summary table (which counts illegal actions) wasn't printed because the watchdog stopped the run; the per-battle rows show 0 random moves. The run stopped at $3.904 because a ninth battle would have crossed its $4.30 cap (`watchdog-dsv4pro.log`); the partial ninth battle is not counted.

- Thinking off (`{"thinking": {"type": "disabled"}}`). With thinking on (the default), every call in the first try (`attempt1/`) timed out at 20 s, and two hand-timed calls at `reasoning_effort: "low"` took 64 s and 77 s with about 6,500 reasoning tokens each, past the 60 s decision clock for a single call.
- Cost is priced at DeepSeek's off-peak cache-miss rates, $0.66 input and $1.98 output per million tokens (api-docs.deepseek.com/quick_start/pricing, read 2026-11-20). That ignores cache-hit discounts, so the real bill is at most this. The watchdog would have stopped the run 5 minutes before peak hours.
- DeepSeek spend for this experiment: $3.90 for this run, plus at most an estimated $0.63 for the 44 timed-out calls of `attempt1/` (assuming each ran to about 7,200 output tokens), plus about $0.03 of hand-timed calls: at most about $4.57 of the $5 cap.

Per-call LLM logs (`llm-*/`) are not committed.
