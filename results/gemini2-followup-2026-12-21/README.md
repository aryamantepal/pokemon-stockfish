# Gemini Decision 2 against Mewtwo, Jev and Porimon (2026-12-21)

One hundred battles against each opponent, all on seed 1, so battle N has the same teams in all three runs. Gemini Decision 2 has `annotated` options throughout, and so does Jev. Porimon runs on DeepSeek chat with its memory off. `gen9randombattlelongtimer`, local engine, 300 s a decision. New spending is capped at $5 over the three runs, both seats included.

## Predictions, written before the first battle

- Against Mewtwo (`v1-search`, no LLM): 35 of 100. Gemini beat Alakazam 70 times in 100, and Mewtwo beats it 78%.
- Against Jev: 72 of 100. Gemini won 7 of 10 in the [first head-to-head](../gemini2-jev-2026-12-21/README.md).
- Against Porimon: 70 of 100. Porimon is about level with Alakazam (18 of 40).

## Result

Gemini Decision 2, `annotated`, 100 battles a row:

| Opponent | Gemini's wins | 95% Wilson interval | Predicted | Latency a decision, mean / p95 | Input tokens a battle | Gemini USD | Opponent USD | Total USD |
|---|---|---|---|---|---|---|---|---|
| Mewtwo (`v1-search`) | 36 | 27.3% to 45.8% | 35 | 157 / 256 ms | 53,744 | 0.537438 | 0 | 0.537438 |
| Jev 1.16.0, `annotated` | 68 | 58.3% to 76.3% | 72 | 146 / 226 ms | 57,697 | 0.576964 | 0.265601 | 0.842565 |
| Porimon (DeepSeek chat) | 72 | 62.5% to 79.9% | 70 | 149 / 226 ms | 59,325 | 0.593249 | 1.483432 | 2.076681 |
| **All three** | | | | | | 1.707651 | 1.749033 | **3.456684** |

Gemini beats Jev and Porimon, and loses to Mewtwo: all three intervals exclude 50%. Mewtwo is our one-turn search and uses no model. As with the earlier LLM agents, a model in the loop has not beaten the no-LLM search.

The annotations come from our own damage calculator, so these figures measure Gemini together with it. Porimon's prompt has numbers from the same calculator.

## Checks

- Gemini made every one of its own decisions: no fallbacks, illegal choices, API errors, timeouts or random moves in 300 battles.
- Porimon gave one unusable reply, in one battle, and `HeuristicBot` played that turn. Without that battle Gemini's score is 72 of 99.
- Mewtwo fell back to the fast sim on 3 decisions over its 100 battles. It played two battles at a time while the other two runs were going.
- USD is counted from tokens at list prices. The bills can be lower: Jev is half price until 2026-12-31, and the DeepSeek balance fell by $0.55 right after the run, against the $1.48 counted here.
- The three runs shared one budget file, so `usd_added_to_cap` in each `summary.json` includes the others' spending; `usd` is the run's own.

Each folder has `results.jsonl` (a line per battle), `decisions.jsonl.gz` and `summary.json`. To rerun a row:

```bash
python -m arena.decision_match --provider gemini --options annotated --benchmark v1-search --matches 100 --seed 1 --out results/my-run
```

That prints the cost estimate and stops; `--allow-spend` plays.
