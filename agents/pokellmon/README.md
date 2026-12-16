# PokéLLMon paper implementation

An independent, paper-inspired `BaseAgent` implementation of **PokéLLMon: A
Human-Parity Agent for Pokémon Battles with Large Language Models**, Sihao Hu,
Tiansheng Huang and Ling Liu (2024): https://arxiv.org/abs/2402.01118.
Upstream research repository: https://github.com/git-disl/PokeLLMon.
No source code or prompts from that repository were copied or vendored.

Each decision combines the visible battle state, local Showdown move/ability
knowledge, explicit type multipliers, and the last eight observations. The same
prompt is sent independently three times (temperature 0.7). Each response selects
a legal action index; plurality wins, with the first valid sample breaking ties.
Invalid samples are excluded and logged. If none succeed, the existing heuristic
fallback plays and the battle is marked as having used fallback. A single legal
action needs no call. There is no search, damage calculator, or model training.

## Offline checks (no API calls)

From the repository root, with requirements installed and the local Showdown
checkout built (`bash scripts/setup_showdown.sh`, or set `SHOWDOWN_DIR`):

```sh
.venv/bin/python -m pytest tests/test_pokellmon.py -q
.venv/bin/python -m agents.pokellmon.smoke
```

The unit tests inject a small knowledge fixture and need no Showdown installation.
The smoke check loads real local Showdown descriptions and runs two full fast-sim
matches with scripted responses. Its win rate is not an LLM strength measurement.

## Live testing

Choose the provider and model explicitly. The shared `arena.llm` client supports
local Ollama and the existing configured cloud providers, logs calls under
`logs/llm/`, and enforces the existing daily budget. For a model already installed
in a running local Ollama instance:

```sh
export POKELLMON_PROVIDER=ollama
export POKELLMON_MODEL='<your-installed-model-name>'
export ARENA_LLM_DAILY_TOKENS=100000
.venv/bin/python -m arena.run \
  --challenger agents/pokellmon/agent.py --benchmark v0-heuristic \
  --engine showdown --server localhost:8000 \
  --format gen9randombattlelongtimer --timeout 300 --matches 2 \
  --results-jsonl /tmp/pokellmon-results.jsonl
```

Start the local Showdown server first as described in the main README; the
long-timer format must be installed on that server. For cloud models, set the
provider's API-key environment variable and select a model supported by
`arena.llm.PRICES`. Obtain maintainer approval before each paid testing run, per
AGENTS.md. Initial development used offline tests. Two paid runs exist: the
explicitly approved 2026-11-24 DeepSeek smoke test, 2 battles
([the test report](../../results/pokellmon-deepseek-2026-11-24/README.md)), and
the 2026-11-25 Claude Opus 5.5 run, 6 battles
([report](../../results/pokellmon-opus-2026-11-25/README.md)). Opus 5.5 always
thinks and rejects `temperature`, so that run set the agent's
`votes` to 1, `max_tokens` to 1024 and `extra` (low effort, a JSON schema).
The defaults above (3 votes, 80 tokens) are unchanged.
Budget caps are checked before each call; the final call can cross a cap.

Calls are sequential, at most 60 seconds each, with retries disabled and a
180-second total call budget. Use the 300-second decision clock, not the CPU
League's default 500 ms. Decision logs contain votes, legal choices and sample
errors; the existing match JSONL includes fallback, latency and usage fields.
The agent is not hosted: it is in no hosted roster, deployment or leaderboard.

## Differences from the paper

- Gen 9 Arena interface and selectable models; the paper tested GPT-4 in Gen 8.
- Knowledge comes from the installed Showdown text data instead of Bulbapedia.
  Descriptions load before play and require no network during a battle.
- Feedback compares snapshots: HP, status, boosts, items, abilities, active changes
  and field conditions. The current `BattleState` does not expose raw turn events,
  actual opposing actions, execution order, or explicit immunity messages. We do
  not infer those from net HP changes. Adding protocol-event feedback is required
  for closer reproduction of the paper's feedback component.
- Eight-observation history, JSON action indices, tie-breaking, time limits and
  heuristic error fallback are implementation choices, not claimed paper settings.
- This is ready for experimental evaluation, not a verified reproduction of the
  paper's reported win rate. Use real Showdown for strength measurements.

For DeepSeek, use `POKELLMON_PROVIDER=deepseek` and
`POKELLMON_MODEL=deepseek-flash`. This agent explicitly disables DeepSeek thinking
mode so the short response budget is used for the action JSON. Export the key
before using `arena.run` (it does not automatically load `.env.local`).
