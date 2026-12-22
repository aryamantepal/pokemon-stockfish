# Gemini Decision 2 against Alakazam, 100 battles a variant (2026-12-21)

One hundred battles with `bare` options and one hundred with `annotated`, on the seed of the [Jev runs](../jev-alakazam-2026-12-21/README.md) (2240), `gen9randombattlelongtimer`, local engine, 300 s a decision, model `gemini-decision-2`. The opponent is Alakazam (`v0-heuristic`), not the Porimon that #225 asks for. New spending is capped at $1.00, including a 2-battle probe of the API on seed 224 (`probe/`).

## Prediction, written before the first battle

- `bare`: 20 of 100, a little above Jev's 12.
- `annotated`: 45 of 100, level with Jev's 44.
- `annotated` beats `bare` on the paired test with p below 0.001.

## Result

| Options | Wins | 95% Wilson interval | Voluntary switches | Input tokens a battle | Cost a battle |
|---|---|---|---|---|---|
| `bare` | 55 of 100 | 45% to 64% | 189 of 2,189 turns (9%) | 20,691 | $0.0021 |
| `annotated` | 70 of 100 | 60% to 78% | 454 of 2,218 turns (20%) | 47,956 | $0.0048 |

Paired on the same seeds:

| Comparison | Gap | 95% interval | Won only by the first / only by the second | McNemar p |
|---|---|---|---|---|
| `annotated` v `bare` | +15 points | +2 to +28 | 29 / 14 | 0.03 |
| Gemini v Jev, `annotated` | +26 points | +14 to +38 | 35 / 9 | 0.0001 |
| Gemini v Jev, `bare` | +43 points | +33 to +54 | 45 / 2 | 1.6e-11 |

Gemini did much better than predicted with both kinds of options, and the gain from annotation was smaller and less certain than predicted (p = 0.03, not below 0.001).

`annotated` beats Alakazam. `bare` is not shown to: its interval includes 50%. For context, Mewtwo, our one-turn search, wins 78% against Alakazam (622 of 800, `docs/showdown-baselines.md`), but on other seeds, so this is not a measured gap.

With annotations Gemini took 433 of the 494 guaranteed KOs it was offered, and chose an attack that does no damage 43 times. The annotations come from our own damage calculator, so that figure measures Gemini together with it.

There were no fallbacks, illegal choices, API errors, timeouts or random moves in the 200 battles, and replies took about 130 ms on average. The runs cost $0.686 at the paid price, or $0.699 with the probes. They shared one budget file, so `usd_added_to_cap` in each `summary.json` includes the other run's spending; `usd` is the run's own.

## Probes

`probe/` (2 battles) ran while the API key was on the free tier and hit its limit of 50,000 input tokens a minute, so `HeuristicBot` played 4 of its 37 decisions. `probe-paid/` (2 battles) repeated it on the paid tier with no errors. After that the client's retries went from 4 to 6, to outlast a one-minute limit; no run needed them. Neither probe counts towards the result.

This says nothing about Porimon; the [follow-up](../gemini2-followup-2026-12-21/README.md) plays it, Mewtwo and Jev. Gemini Decision 1 has not been run.
