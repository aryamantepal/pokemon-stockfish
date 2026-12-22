# Decision models as battle agents

A decision model scores a fixed list of options and returns a probability for each. `agents/jev` (Jev, [#224](https://github.com/aryamantepal/pokemon-stockfish/issues/224)) and `agents/gemini_decision` (Gemini Decision 1 and 2, [#225](https://github.com/aryamantepal/pokemon-stockfish/issues/225)) play the option with the highest probability. Against Alakazam, 100 battles each on the same seeds:

| | `bare` | `annotated` |
|---|---|---|
| [Gemini Decision 2](../results/gemini2-alakazam-2026-12-21/README.md) | 55% | 70% |
| [Jev](../results/jev-alakazam-2026-12-21/README.md) | 12% | 44% |

[Gemini Decision 2 with `annotated` options](../results/gemini2-followup-2026-12-21/README.md) then won 36 of 100 against Mewtwo (95% interval 27% to 46%), 68 against Jev (58% to 76%) and 72 against Porimon (63% to 80%). It has not beaten the no-LLM search.

Not run: Gemini Decision 1, Jev against Porimon, and `bare` options against anyone but Alakazam.

Both share `agents/decision/base.py`. The model gets the position and battle log Porimon gets, without Porimon's damage report. `bare` options are names only. `annotated` options add damage range, type effectiveness, KO chance, speed order and the opponent's best attack. If a call fails or the pick was not offered, `HeuristicBot` plays the turn and it is counted.

## Running it

```bash
python -m arena.decision_match --provider jev --options bare --matches 10 --seed 224 --out results/jev-bare-smoke
```

This prints the estimate and stops. `--allow-spend` plays, and needs the maintainer's OK each time. Use the same `--seed` for every variant, then compare them with `python -m arena.paired`. Pass `--model gemini-decision-1` for the older Gemini model.

The $8 cap (`--max-usd`) covers both seats, every worker and all runs that share `--budget-file`. A run stops at the first finished battle after the cap is reached. Leave the battles with fallback turns in the log, and say how many there were.

## API facts, read 2026-12-21

| | Jev | Gemini Decision 1 and 2 |
|---|---|---|
| Model | `jev-1.16.0` (`jev-latest` still points to 1.14.0) | `gemini-decision-1`, `gemini-decision-2` |
| Input price per million tokens | $0.042, half that until 2026-12-31 | $0.10 paid, free tier available |
| Output price | free | none |
| Rate limits | shown only in the TypeSafe console | free tier: 200 requests and 50,000 tokens a minute, 10,000 requests a day |
| Option order | not documented | keys sorted alphabetically, ties go to the first |
| Model ID in the reply | yes | no |

We send keys in alphabetical order to both. The cap counts Jev at its full price and Gemini at its paid price, so it can overstate the bill. On Gemini's free tier, Google may use the prompts to improve its products.

Prompts average about 2,300 characters for `bare` and 4,400 for `annotated`, over 20 battles with a fake model. The estimate assumes 1,500 and 3,000 tokens a call and 30 calls a battle, which is on the high side.
