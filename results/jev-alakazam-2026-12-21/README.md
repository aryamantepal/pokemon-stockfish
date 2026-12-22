# Jev against Alakazam, 100 battles a variant (2026-12-21)

One hundred battles with `bare` options and one hundred with `annotated`, on the same seed (2240, not the smoke run's), `gen9randombattlelongtimer`, local engine, 300 s a decision, model `jev-1.16.0`. The opponent is Alakazam (`v0-heuristic`), not the Porimon that #224 asks for. New spending is capped at $0.50 over both runs.

## Prediction, written before the first battle

- `bare`: 8 of 100. It won 0 of 10 in the [smoke run](../jev-smoke-2026-12-21/README.md).
- `annotated`: 45 of 100. It won 5 of 10 there.
- `annotated` beats `bare` on the paired test with p below 0.001.

## Result

| Options | Wins | 95% Wilson interval | Voluntary switches | Input tokens a battle | Cost a battle |
|---|---|---|---|---|---|
| `bare` | 12 of 100 | 7% to 20% | 225 of 2,203 turns (10%) | 26,939 | $0.0011 |
| `annotated` | 44 of 100 | 35% to 54% | 706 of 2,500 turns (28%) | 58,635 | $0.0025 |

Annotation is worth +32 points (95% interval +21 to +43). On the same seeds `annotated` won 37 battles that `bare` lost, and `bare` won 5 that `annotated` lost (McNemar p = 4.4e-07). All three predictions were close.

With annotations Jev took 420 of the 451 guaranteed KOs it was offered, and chose an attack that does no damage 27 times. It switched by choice nearly three times as often as with bare options. Whether that helps or hurts was not tested.

The annotations come from the same damage calculator as our own agents, so this measures Jev together with our calculator. At 44%, the pair has not been shown to beat Alakazam, which uses no model.

There were no fallbacks, illegal choices, API errors, timeouts or random moves in 200 battles. The runs cost $0.359 at Jev's full price. They ran at the same time on one budget file, so `usd_added_to_cap` in each `summary.json` includes the other run's spending; `usd` is the run's own.

This says nothing about Porimon, which has not been played.
