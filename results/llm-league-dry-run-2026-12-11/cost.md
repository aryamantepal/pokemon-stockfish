Run: `results/llm-league-dry-run-2026-12-11`, mock (no API call), gen9randombattlelongtimer, 200 battles.

Per opponent, all players pooled, in deepseek tokens:

| opponent | battles | turns per battle | calls per battle | prompt tokens per call | tokens per turn | tokens per battle (min to max) |
|---|---|---|---|---|---|---|
| Magikarp | 40 | 21.5 | 22.9 | 1,385 | 1,568 | 33,680 (19,025 to 116,603) |
| Rampardos | 40 | 20.0 | 22.9 | 1,213 | 1,489 | 29,748 (13,279 to 61,347) |
| Alakazam | 40 | 22.7 | 26.1 | 1,198 | 1,475 | 33,477 (18,160 to 85,981) |
| Mewtwo | 40 | 22.5 | 26.5 | 1,189 | 1,498 | 33,709 (20,261 to 79,970) |
| Arceus | 40 | 22.4 | 26.1 | 1,188 | 1,486 | 33,206 (15,177 to 53,711) |
| all | 200 | 21.8 | 24.9 | 1,231 | 1,503 | 32,764 |

Per model, projected from the pool. A league is 100 battles against each of Magikarp, Rampardos, Alakazam, Mewtwo, Arceus: 500 battles a model.

| model | USD per M tokens (in / out) | tokens per turn | tokens per battle | USD per battle | USD per 100 battles | USD for the league | USD per battle in its own battles (count) |
|---|---|---|---|---|---|---|---|
| deepseek/deepseek-chat | 0.30 / 1.10 | 1,503 | 32,764 | 0.0115 | 1.15 | 5.76 | 0.0124 (25) |
| deepseek/deepseek-flash | 0.30 / 1.20 | 1,503 | 32,764 | 0.0117 | 1.17 | 5.86 | 0.0116 (25) |
| mistral/mistral-small-latest | 0.20 / 0.60 | 1,728 | 37,660 | 0.0085 | 0.85 | 4.25 | 0.0086 (25) |
| mistral/mistral-medium-latest | 0.50 / 2.50 | 1,728 | 37,660 | 0.0237 | 2.37 | 11.84 | 0.0253 (25) |
| mistral/mistral-large-latest | 2.00 / 6.00 | 1,728 | 37,660 | 0.0850 | 8.50 | 42.50 | 0.0866 (25) |
| anthropic/claude-haiku-5-5 | 0.10 / 0.50 | 2,277 | 49,642 | 0.0062 | 0.62 | 3.12 | 0.0058 (25) |
| anthropic/claude-sonnet-5-5 | 2.00 / 10.00 | 2,277 | 49,642 | 0.1248 | 12.48 | 62.41 | 0.1148 (25) |
| anthropic/claude-opus-5-5 | 4.00 / 20.00 | 2,277 | 49,642 | 0.2496 | 24.96 | 124.82 | 0.2462 (25) |

The whole league, 8 models: 4,000 battles, USD 260.55.
