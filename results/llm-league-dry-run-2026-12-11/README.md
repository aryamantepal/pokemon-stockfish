# LLM League dry run with a mock model (#201)

**Money spent: $0.** No model was called. The league runner removed every API key from the battle processes' environment, and the mock never reads one.

## Result in one paragraph

A battle took about 25 model calls and 33,000 tokens as DeepSeek's tokenizer counts them, or 21.8 turns at 1,500 tokens a turn. The numbers are nearly the same against each of the five hosted bots. Mistral's tokenizer counts the same text as about 15% more tokens and Claude's as about 50% more. A league of 100 battles against each bot, 500 battles a model, would cost $3 for Claude Haiku 5.5, $4 for Mistral Small, $6 for DeepSeek chat or flash, $12 for Mistral Medium, $43 for Mistral Large, $62 for Claude Sonnet 5.5 and $125 for Claude Opus 5.5, or $261 for all eight. The mock's tokens per battle are within noise of real DeepSeek chat battles on the same prompt (below).

## Cost table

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

The last column prices each model's own 25 dry-run battles. It differs from the projection only by the random teams those battles drew. Sonnet's 25 came out 8% under the pool of 200.

## What ran

`python -m arena.llm_league run --mock --battles 5`: the 8 priced models in `arena.llm.PRICES` (all but `deepseek-reasoner`, whose reasoning tokens the mock can't count) each played the 5 hosted bots 5 times, 200 battles in `gen9randombattlelongtimer` on Showdown's own simulator (`--engine local`), 1 worker at `nice 19`, 300 s per decision. Arceus ran with one lookahead process (`ARCEUS_SIM_WORKERS=1`), as the hosted copy does.

Each player is `agents/llm_player`: Porimon's prompt (the position, this battle's turns so far, the damage calculator's numbers, the legal actions numbered) with the long-term notes and the post-battle reflection call off. A decision with one legal action makes no call.

## How the mock stands in for a model (`arena/llm_mock.py`)

* **Prompts are real.** The player builds the same prompt it would send. The mock counts its characters.
* **Tokens are characters over a measured ratio.** From the logs of earlier paid runs: DeepSeek chat used 3.02 characters a prompt token and 3.58 a reply token on this exact prompt (3,325 Porimon calls, #179). No Mistral or Claude run used this prompt, so I scaled DeepSeek's numbers by each one's ratio to DeepSeek on PokeChamp's prompts. Mistral Medium had 0.87 times DeepSeek's characters per token (2,652 calls against 3,701), and Claude Opus 5.5 0.66 times (680 calls; the slope of tokens over characters, which leaves out the 144 tokens its JSON schema added to every call). I assumed Claude Haiku and Sonnet share Opus's tokenizer.
* **The reply is DeepSeek-sized.** `{"thought": ..., "action": n}` padded to 302 characters, the mean of DeepSeek chat's Porimon replies. The action is HeuristicBot's choice, so the mock plays like Alakazam and battles last about as long as they do for a real model of that strength.
* **Prices come from `arena.llm.PRICES`.** USD per million tokens, uncached, last checked against the providers' lists on 2026-11-24, not live.

## Check against real battles

Real DeepSeek chat battles on the same prompt with notes off (`results/porimon-2026-12-07/deepseek-nomemory-mewtwo.jsonl`, 40 battles against Mewtwo, #179) used 35,337 tokens a battle (95% interval of the mean ± 3,263), 25.7 calls and $0.0124. The dry run's 40 battles against Mewtwo used 33,709 (± 3,519) DeepSeek tokens and 26.5 calls. The intervals overlap.

The mock also plays like a model of that strength. It won 40 of 40 against Magikarp, 36 against Rampardos, 20 against Alakazam, 5 against Mewtwo and 5 against Arceus. Real DeepSeek chat won 18 of 40 against Alakazam and 3 to 5 of 40 against Mewtwo.

With Porimon's notes on, real battles against Mewtwo used 42,627 tokens, because the notes lengthen the prompt. The league's player has them off.

## Not modelled

* Reasoning tokens. A model that thinks before it answers bills those tokens as output. The player turns thinking off only for `deepseek-flash`; check each model's default before a paid run.
* Retries after an unusable answer. Real DeepSeek needed one in 11 of 3,325 calls (0.3%), too few to matter.
* Battle length depends on how the model plays. The mock plays like Alakazam. A weaker model loses faster against the strong bots, so it costs less; a model that stalls costs more.
* Prompt caching. Only the system prompt (609 characters, about 200 tokens) repeats from call to call; the rest of each prompt changes every turn, so a cached prefix would save little.
* Latency and the clock. The mock answers in milliseconds. Real DeepSeek took 1.4 s a decision (#179), far inside the 300 s limit.

## Reproduce

```bash
export SHOWDOWN_DIR=$PWD/.showdown PYTHONPATH=$PWD
nice -n 19 python -m arena.llm_league run --mock --battles 5 --out results/llm-league-dry-run-2026-12-11
python -m arena.llm_league cost results/llm-league-dry-run-2026-12-11 --league-battles 100
```

The paid phase is the same command without `--mock`, with `--max-usd` (one cap shared by every player) and each provider's key set. Nobody has run it.

## Files

* `league.json`: what was asked for and the pairs played.
* `<provider>-<model>--vs--<opponent>.jsonl`: one line per battle (outcome, turns, calls, prompt and reply tokens, USD as that model).
* `cost.md`, `cost.json`: the cost table above, from `python -m arena.llm_league cost`.
