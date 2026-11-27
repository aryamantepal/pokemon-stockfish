# Challengers against Arceus: 16 sims per pair (2026-11-26, $0)

`pokechamp_nollm` at Arceus's settings (depth 2, top 2 actions, 2 worst replies, 2 sims at the second turn, λ = 1.0) but with **16 sims per pair** at the first turn, against Arceus itself (`v2-pokechamp`, 8 sims). This tests the one open lead in `../pokechamp-depth-k-2026-11-25/` stage 4: 16 sims were 6 points ahead of 8 against Mewtwo (p = 0.12).

## Before battle 1

- **Prediction:** 16 sims wins 50–56%. A real gain over its own 8-sim self is probably small, and 100 battles (95% Wilson about ±10 points) will likely not tell it apart from 50%.
- **Commit:** 4917a84 (origin/main), worktree `pokemon-stockfish-arceus`, branch `arceus-challenger`.
- **Machine:** Apple M5, 10 cores, macOS 26.5.2. Shared with session-1's 300-battle Arceus vs Mewtwo rerun (2 battles at a time), an Ollama llama-server, and BTLEServer holding one core. 3 concurrent battles in total.
- **Server:** this worktree's own `.showdown` copy, `node pokemon-showdown start --no-security 18200`. The copy's `config/config.js` was the Arena's, and its name guard crashed Showdown on the first login (`guard.nameStatus is not a function`), so no battle was played. It was moved to `config.arena.js` and replaced with Showdown's stock `config-example.js`; the run restarted at 22:25.
- **Opponent load:** `ARCEUS_SIM_WORKERS=1`, as on the hosted Arena. The challenger also uses 1 Node sim process.
- **Command:** `results/arceus-challengers-2026-11-26/run.sh n16 100 POKECHAMP_SAMPLES=16`, which runs

  ```
  ARCEUS_SIM_WORKERS=1 POKECHAMP_DEPTH=2 POKECHAMP_TOPK=2 POKECHAMP_TOPK_REPLIES=2 POKECHAMP_SAMPLES=16 \
  POKECHAMP_SAMPLES2=2 POKECHAMP_LAMBDA=1.0 LANGFUSE_HOST= LANGFUSE_BASE_URL= \
  python -m arena.run --challenger agents/pokechamp_nollm/agent.py --benchmark v2-pokechamp --engine showdown \
    --server localhost:18200 --matches 100 --timeout 60 \
    --results-jsonl results/arceus-challengers-2026-11-26/n16.jsonl > results/arceus-challengers-2026-11-26/n16.out 2>&1
  ```
- **Start time:** 2026-11-26 22:22 EST

## Result (finished 2026-11-26)

| challenger | wins vs Arceus | 95% Wilson | mean / max decision |
|---|---|---|---|
| Arceus's search with 16 sims per pair | 54/100, 54% | 44–63% | 994 ms / 3,675 ms |

- **No measured difference from Arceus:** z = 0.80 against 50%, p = 0.42. The prediction (50–56%, not separable from 50%) held.
- **Together with stage 4 against Mewtwo** (+6 points, p = 0.12), 16 sims looks at most a few points stronger than 8. More sims is not the way past Arceus; the next lever is the evaluation (`scripts/fit_evaluation.py`), not the search settings.
- **Exclusions:** none. No timeouts, random moves, exceptions or unplayed battles.
- **Fast-sim fallback:** 0 lines on either side. `pokechamp_nollm` and Arceus log it only when the lookahead engine throws, not when slow, so it does not measure load here. session-1's 300-battle Arceus vs Mewtwo rerun shared the machine for most of this run.

`run.sh <name> <matches> [env...]` plays one config; `n16.jsonl` is per battle, `n16.out` the full log, `showdown.log` the server's.
