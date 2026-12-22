# Jev against Alakazam, smoke run (2026-12-21)

Ten battles with `bare` options and ten with `annotated`, on the same seed (224), `gen9randombattlelongtimer`, local engine, 300 s a decision. The opponent is Alakazam (`v0-heuristic`), not the Porimon that #224 asks for, because Porimon's DeepSeek calls cost more than the decision model does. Spending is capped at $0.10 over both runs.

## Prediction, written before the first battle

- `bare`: 3 of 10. The model gets names only and must know the type chart and damage itself.
- `annotated`: 5 of 10. The options carry most of the numbers Alakazam uses.
- Ten battles can't separate the two. The run checks that the API, fallback count, logs and cost work.

## Result

| Options | Wins | 95% Wilson interval | Input tokens a battle | Cost a battle |
|---|---|---|---|---|
| `bare` | 0 of 10 | 0% to 28% | 26,066 | $0.0011 |
| `annotated` | 5 of 10 | 24% to 76% | 47,900 | $0.0020 |

On the same seeds, `annotated` won five battles that `bare` lost and none went the other way (McNemar p = 0.0625). That points towards annotation helping, but ten battles are too few to say so. `bare` did worse than predicted and `annotated` matched.

Every decision was the model's own: no fallbacks, illegal choices, API errors, timeouts or random moves in 20 battles, and the option picked was always the action played. Replies took about 155 ms on average. The cap counted $0.031 at Jev's full price.

This says nothing about Porimon, which has not been played.
