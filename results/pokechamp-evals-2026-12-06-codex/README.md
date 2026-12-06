# Decision evals: Codex against the no-LLM roles (#159)

The eval suite run with Codex (`gpt-6-luna`, low reasoning) in all three of PokeChamp's LLM roles, through the local Codex CLI (`llm:codex/gpt-6-luna`, `CodexTransport` in `arena/llm.py`). It ran on the maintainer's ChatGPT plan, so there was no per-call bill. Branch `evals-decision-suite-159` at `59562bb`, 269 cases, 2 repeats, 31 minutes.

```bash
SHOWDOWN_DIR=.showdown LANGFUSE_HOST= ARENA_LLM_DAILY_TOKENS=0 PYTHONPATH=$PWD \
  pytest -q tests/evals --run-evals --eval-backend llm:codex/gpt-6-luna --eval-out results/pokechamp-evals-2026-12-06-codex
```

`ARENA_LLM_DAILY_TOKENS=0` turns off the client's token cap: Codex wraps each prompt in about 18,000 tokens of its own instructions, so the token counts here are mostly that overhead.

## Result (full table in `compare.md`)

| check | no-LLM roles | Codex |
|---|---|---|
| propose: a good action among the candidates | 60% (15/25) | 64% (16/25) |
| predict: the opponent's real move among the predictions | 97% (29/30) | 83% (25/30) |
| evaluate: orders sibling positions right | 65% (26/40) | 62% (25/40) |
| evaluate: same score twice, within 5% of the range | 100% (40/40) | 12% (5/40) |
| legality | 100% | 1 illegal proposal in 30 |
| known failures, propose | 4/5 | 4/5 |
| known failures, evaluate | 6/6 | 4/6 |
| time per call | 0.1 to 0.3 s | 5 to 15 s |

Codex is no better than the no-LLM roles in any role. Propose is within noise. Predict and evaluate are worse. Its leaf scores moved by up to 0.3 between two calls on the same position, which matches the earlier finding that LLM scorers are too noisy for minimax (`results/pokechamp-leaf-diagnostic-2026-11-20/`). Each call is 25 to 125 times slower.
