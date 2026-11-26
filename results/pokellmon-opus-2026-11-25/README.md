# PokéLLMon on Claude Opus 5.5 against Alakazam (2026-11-25, $8.21)

`agents/pokellmon` on `claude-opus-5-5`, playing Alakazam (`v0-heuristic`) in `gen9randombattlelongtimer` on local Showdown, 300 s clock. Paid, approved by the maintainer at $15–20 for all Opus tests that day. `run.py <matches> <cap>` reproduces it; its budget file covers every invocation together.

Settings that differ from the DeepSeek smoke test (`../pokellmon-deepseek-2026-11-24/`):
- **1 vote instead of 3.** Opus 5.5 always thinks and rejects `temperature`, so three samples of one prompt would mostly repeat one answer.
- **Low effort and a JSON schema** (`{"action": <int>}`) through `output_config`, and `max_tokens` 1024 so thinking doesn't cut the answer off. `PokeLLMonAgent.votes`, `.max_tokens` and `.extra` are new class attributes for this; the defaults are unchanged.

| run | battles | wins | 95% Wilson | spent |
|---|---|---|---|---|
| probe (`probe-battles.jsonl`) | 1 | 0 | | $1.52 |
| main (`battles.jsonl`) | 5 | 4 | | $6.69 |
| **both** | **6** | **4 (67%)** | 30–90% | **$8.21** |

- **Cost:** $1.37 a battle on average ($0.69 to $1.96), about 25 calls a battle, about 13k input tokens a call. That is about 7× the DeepSeek smoke test's $0.19 a battle.
- **Speed:** 2.0–3.9 s mean decision, 9.7 s at most. No timeouts, random moves, exceptions or LLM fallbacks.
- **Immunities:** Opus never attacked into an immunity (0 `-immune` lines on its opponent). The DeepSeek run did twice in 2 battles.
- **Six battles can't measure a win rate.** For comparison, Alakazam's mean win rate across the reference pool is 69%, and SearchBot beats it about 78% of the time.
