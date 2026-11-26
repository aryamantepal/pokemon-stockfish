# PokeChamp leaf scorer: offline diagnostic (2026-11-20)

Why does PokeChamp with the LLM as leaf scorer (`agents/pokechamp_ablation`, `POKECHAMP_LLM_ROLE=leaf`, 8 sims per pair, lambda 1.0) win 0 of 15 against Mewtwo, when the same search with SearchBot's `evaluate_state` (`agents/pokechamp_nollm`) wins 57 of 100? This folder measures the scorer on recorded positions without playing battles against paid models. Steps 1 to 4 and 6 call no model; step 5 and the sections after it record the paid scoring runs ($1.59 plus $2.56 for Opus). Explanations below are hypotheses unless a number backs them.

Run everything from the repo root with `PYTHONPATH=$PWD LANGFUSE_HOST=`.

## What each step does and found

### 1. Record positions (`record_positions.py`, free)

Plays local Showdown battles of `pokechamp_nollm` (N=8, lambda 1.0) against `v1-search` through `arena.run`. Two wrappers around `search.minimax` and `ShowdownSimEngine.step_many` capture the unfinished leaves the search scores. No agent code changed. Two runs of 16 battles (seeds 2 and 3, 19 battles with a kept position) gave **309 positions**:

- 93 singles, drawn at random from decisions across the battles (turns 2 to 39).
- 27 pair groups, 216 sims: 9 decisions, 3 (ours, theirs) pairs each, all unfinished sims of each pair kept together (`group` = decision + pair).

Files: `positions.pkl` (a stream of pickled dicts with `state` and `opp_state`), `positions.jsonl` (id, battle, turn, decision, group, sim, and the exact `evaluate_prompt` messages). The commands were `--battles 16 --seed 2` (script defaults) and `--battles 16 --seed 3 --pair-prob 0.025 --max-pair-decisions 5 --single-prob 0.015 --max-singles 25`. An earlier trial with higher sampling rates kept all its positions from the first four battles, so I discarded it.

### 2. Heuristic score (`heuristic_and_truth.py`, free)

`SearchBot.evaluate_state(state, opp_state)` for each position, as `heuristic_roles` uses it. Range -1.68 to 10.00, median 3.57. It is not a probability, so only ranks are compared.

### 3. Ground truth (`heuristic_and_truth.py`, free)

40 playouts per position on `ShowdownSimEngine` with a fresh seed each, `HeuristicBot` choosing both sides, at most 40 turns. Win fraction counts a draw as half and leaves unresolved playouts out. **This is biased toward the heuristic, because heuristic bots play out both sides.** It is also noisy: the mean binomial standard error of one position's estimate is 4.8 points (filled set).

The position only lists the opponent Pokémon revealed so far. Playouts that wipe that list stop with no winner (the opponent still has unseen Pokémon), so I report two sets:

| set | our wins | losses | draws | unresolved: turn cap | unresolved: unseen Pokémon | positions with no resolved playout |
|---|---|---|---|---|---|---|
| strict (revealed Pokémon only) | 2681 | 3066 | 2 | 20 | **6591** | **119 of 309** |
| filled (unrevealed bench replaced) | 6323 | 5685 | 33 | 319 | 0 | 0 |

12,360 playouts each. "Filled" replaces each unrevealed opponent slot with a healed copy of a Pokémon (with its sampled set) from another recorded battle, a fresh draw per playout. It is not the opponent's real bench. Strict playouts that do finish are a selected group: the unresolved ones are the opponent-wipes, so strict truth is mostly "our whole team died". I use the filled set as the main ground truth and list the strict one beside it.

**Heuristic against ground truth** (`analysis.md`, `analysis_scatter.png`):

- Spearman vs filled truth: **0.24** (n=309).
- Spearman vs strict truth: **-0.22** (n=190, the positions with at least one resolved playout).
- In the scatter, positions scored 8 to 10 by the heuristic have playout win rates of about 25 to 75%, not near 100%. I did not find out why.
- Within-decision pair ranking (9 decisions, 3 pairs each): the heuristic's best pair is the ground truth's best pair in 56% of decisions, chance 33%. Nine decisions is too few to lean on.
- Within one pair, the correlation between the heuristic's deviation from the pair mean and the ground truth's is 0.30.

So on this ground truth the heuristic is a weak but positive ranker overall, and it is the scorer that won 57/100. A model that tracks the ground truth no better than that would not be unusual. The point of the paid run is whether models track it at all, and whether they agree with each other.

### 4. Parse audit (`parse_audit.py`, free, on the 19,216 logged DeepSeek leaf replies)

| measure | value |
|---|---|
| replies with no number (silently parsed as 0.5) | 4 |
| replies that are not a bare integer | 136 (0.7%); 39 of them parse below 0.10 |
| parsed score mean / sd | 0.509 / 0.116 |
| replies in 45 to 60 / in 30 to 70 | 36.5% / 93.5% |
| exactly 50 | 1.1% |
| multiples of 5 / of 10 | 4.2% / 2.1% (the prompt asked for exact numbers, not round ones) |
| distinct values | 97 |
| most common replies | 63 (10.5%), 42, 43, 57, 58, 41, 52 |

Scores below 20 are 0.9% of replies and above 80 are 0.8%. The replies are not clamped by the parser: the band is what the model wrote. The 136 prose replies take the first number in the text ("I have 3 healthy..." parses as 0.03), so the parser mishandles a small share of replies, not enough to explain a 0/15 result.

Edge cases of `parse_score` (table in `parse_audit.py` output): `53.`, `0.6`, `100`, `65%`, `57.5` parse as a reader would. `Score: 7/10` gives 0.07 (a reader means 0.7), `Turn 3: 55` gives 0.03, and `I'd say 60-65` gives 0.6. `1` gives 0.01. I did not change `parse_score`.

### 5. Paid scoring (`score_models.py`, run on 2026-11-21 by `run_paid.sh`)

```bash
python results/pokechamp-leaf-diagnostic-2026-11-20/score_models.py \
  --model claude-haiku-5-5 --provider anthropic --price-in 0.10 --price-out 0.50 --cap-usd 0.50   # real run
... same flags plus --dry-run                                                                     # no paid call
```

Scores every position with `evaluate_prompt`: singles 3 times, pair sims once (**495 calls** on the 309 positions). It appends one line per call to `scores-<model>.jsonl` (raw reply, parsed score, `parse_failed`, tokens, cost, latency) and skips calls already there on a rerun. It refuses to start without `--price-in` and `--price-out`, and a real run without `--cap-usd`. Before each call it reserves a worst case (largest sampled prompt x 1.25 in, plus `max_tokens` out), and skips the call if spent + reserved + worst case would pass the cap. `LLMClient`'s own `DailyBudget` is a second guard. Only thinking tokens can make a call cost more than its bound, and `max_tokens` bounds those.

Anthropic goes through the official SDK (`AnthropicTransport` in `arena/llm.py`, `anthropic` added to `requirements.txt`). `temperature` is never sent. Thinking settings, checked on 2026-11-20 against the free `models.retrieve` capabilities, not guessed:

| model | thinking | sent |
|---|---|---|
| `claude-haiku-5-5` | accepts `disabled` | `{"type": "disabled"}`, `max_tokens` 256 |
| `claude-sonnet-5-5` | rejects `disabled`; accepts `between_tools` | `{"type": "between_tools"}`, `max_tokens` 256 |
| `claude-opus-5-5` | accepts only `adaptive` | nothing sent, so it keeps its default thinking; `max_tokens` 1024 |

I did not send a request to confirm that `between_tools` turns thinking off for a call with no tools; the capability text says it does ("thinking turned off, and any short progress updates ... come back as thinking blocks"). `--extra-body` overrides all of this. DeepSeek: `deepseek-v4-pro` gets `{"thinking": {"type": "disabled"}}`.

Opus will use thinking tokens, which are billed as output, and I can't predict how many. If its thinking fills `max_tokens` the reply has no text and the row is flagged `parse_failed`; raise `--max-tokens` if that happens.

**Dry-run projections** (`dry_runs.sh`, output in `dry_runs.txt`). 495 calls each. Input tokens are from Anthropic's free `count_tokens` on 12 sampled prompts (the three Claude models count the same here), and for DeepSeek from the logged tokens-per-character ratio (0.304). Output is assumed to be 3 tokens a call. The ceiling is every call using its full `max_tokens`. List prices as you gave them, USD per million tokens, in/out:

| model | price in/out | input tokens, total | projected | ceiling |
|---|---|---|---|---|
| `claude-haiku-5-5` | 0.10 / 0.50 | 482,040 | $0.05 | $0.13 |
| `claude-sonnet-5-5` | 2 / 10 | 482,040 | $0.98 | $2.70 |
| `claude-opus-5-5` | 4 / 20 | 482,040 | $1.96 (thinking not counted) | $13.00 |
| `deepseek-flash` | 0.15 / 0.60 | 315,184 | $0.05 | $0.15 |
| `deepseek-v4-pro` | 0.66 / 1.98 | 315,184 | $0.21 | $0.57 |

DeepSeek prices are off-peak, cache-miss. Peak hours (01:00 to 04:00 and 06:00 to 10:00 UTC, Monday to Friday) cost double. DeepSeek's price page lists the flash model as `deepseek-flash`, not `deepseek-chat`; the earlier ablation logs show the model as `deepseek-chat`, and the parse audit above is of those.

### 6. Analysis (`analyze.py`)

Writes `analysis.md` and `analysis_scatter.png`. It first filled the heuristic row only. Rerunning it after `score_models.py` adds a row per `scores-*.jsonl` with: Spearman vs the heuristic and vs ground truth, whether the scorer's best pair per decision matches the heuristic's and the ground truth's (with the chance rate), mean SD over the 3 repeats of a single, SD across the 8 sims of a pair next to the ground truth's, parse failures and errors, and a score histogram. It also prints the Spearman matrix between all scorers and the ground truth. The question it is built to answer is whether model scores track the ground truth and each other, not which scorer scores highest.

## Results of the paid run (2026-11-21)

495 calls per model on the same 309 positions, prompt unchanged from the battles. Full tables in `analysis.md`.

| scorer | Spearman vs filled truth | vs strict truth (n=190) | vs heuristic | repeat SD, pts | SD over a pair's 8 sims, pts | within-pair corr with truth | parse failures |
|---|---|---|---|---|---|---|---|
| heuristic | 0.24 | -0.22 | n/a | 0 | n/a | 0.30 | 0 |
| claude-haiku-5-5 | 0.30 | 0.52 | -0.12 | 7.1 | 6.0 | -0.06 | 0 |
| claude-sonnet-5-5 | 0.47 | 0.42 | 0.18 | 2.8 | 4.3 | -0.04 | 0 |
| deepseek-flash | 0.21 | 0.14 | 0.14 | 8.0 | 8.1 | -0.01 | 7 |
| deepseek-v4-pro | 0.18 | 0.18 | 0.02 | 10.9 | 11.7 | -0.07 | 0 |
| claude-opus-5-5 (2026-11-25) | 0.48 | 0.53 | -0.01 | 2.2 | 3.1 | -0.09 | 0 |

Ground truth's own SD over a pair's 8 sims is 4.8 points.

Within a decision, the pair-mean ground truth of the best pair beats the second-best by a median of 2.9 points (mean 7.4, 9 decisions).

What was measured:
- **Parsing is not the cause.** 0 to 7 failures in 495 per model. Flash's 7 were replies that began reasoning in prose and were cut off at 16 tokens.
- **Across positions, the models track the playouts at least as well as the heuristic does.** Sonnet tracks them best, at 0.47. The models also agree with each other (Haiku–Sonnet 0.46, Sonnet–v4-pro 0.36) more than with the heuristic.
- **Within one pair, no model tracks the 8 sims.** Correlation with the truth is -0.07 to -0.01, against 0.30 for the heuristic. Each model's spread over the 8 sims is about the size of its spread when the same position is asked 3 times. So the differences it reports between sims look like repeat noise.
- **One DeepSeek call varies by 8 to 11 points on the same position.** That is larger than the median 2.9-point gap between the best and second-best pair.

Hypothesis, not tested in battles: with one leaf per pair, each pair's value is one noisy draw, and minimax takes the minimum over the replies. Noise of 8 to 11 points against gaps of about 3 would then pick pairs nearly at random, which would fit 0/15 and 1/8. The heuristic is deterministic and follows within-pair differences. It ranks positions across battles worse than the models do, yet it wins 57%. That fits search needing consistent small comparisons more than a good absolute estimate. Sonnet had the lowest repeat noise (2.8) when this was written; Opus later measured 2.2 (see below). Sonnet would have been the one model worth a battle test, at about $1.27 a battle.

Run notes:
- Sonnet 5.5 ignored "Reply only with the number". Its one test reply, `sonnet-prose-reply.jsonl`, was 256 tokens of prose, and the parser read its first number as 6. It was scored with a JSON schema of one integer (`output_config`, in `run_paid.sh`), which adds about 185 input tokens a call. The other models got the plain prompt.
- `deepseek-flash` thinks by default. A first run (`flash-thinking-on-empty.jsonl`) billed 256 thinking tokens a call and returned empty text, so every call was a parse failure. It was rerun with `{"thinking": {"type": "disabled"}}` and `--max-tokens 16`. The ablation's `deepseek-chat` id did not think.
- A rerun used to skip calls that had failed. `score_models.py` now retries them.

| model | calls | input / output tokens per call | latency mean / max | cost |
|---|---|---|---|---|
| claude-haiku-5-5 | 495 | 943 / 15 | 0.64 s / 2.1 s | $0.050 |
| claude-sonnet-5-5 | 495 (+1 prose test) | 1,128 / 8 | 1.43 s / 2.9 s | $1.160 |
| deepseek-flash | 495 (+495 thinking-on) | 637 / 1 | 0.93 s / 36.2 s | $0.173 |
| deepseek-v4-pro | 495 | 636 / 1 | 1.29 s / 36.1 s | $0.209 |

Total: $1.21 Anthropic, $0.38 DeepSeek, $1.59 in all. Every model stayed under its cap.

## Opus 5.5 (2026-11-25, $2.56)

The same 495 calls on `claude-opus-5-5`, approved with the day's Opus tests. Opus 5.5 can't turn thinking off, so it ran at low effort with a JSON schema of one integer and `max_tokens` 1024 (`run-opus.out`). It averaged 38 output tokens a call, thinking included, and $0.0052 a call.

- **The lowest repeat noise yet,** 2.2 points, the first model below the 2.9-point median gap between a decision's best two pairs. It also tracked ground truth across positions best (0.48).
- **Within a pair, still noise:** correlation with the truth over a pair's 8 sims was -0.09, as for every other model.
- So Opus is consistent, but its small differences between sibling positions don't follow the playouts. That fits using it to break ties between root actions, which the battle test in `../pokechamp-tiebreak-opus-2026-11-25/` tried at small scale.

## Limits

- 309 positions from 19 battles of one matchup. 9 decisions for the pair ranking.
- Ground truth comes from heuristic playouts with a stand-in opponent bench. A scorer that disagrees with it may be right.
- `positions.pkl` depends on the repo's `BattleState` classes. Rebuild it with `record_positions.py` if they change.
- The cost projections use my token estimates and list prices that were verified separately.

## Files

`record_positions.py`, `heuristic_and_truth.py`, `parse_audit.py`, `score_models.py`, `analyze.py`, `common.py`; data `positions.pkl`, `positions.jsonl`, `heuristic.jsonl`, `ground_truth.jsonl`, `parse_audit.json`, `dry_runs.txt`, `analysis.md`, `analysis_scatter.png`; tests in `tests/test_leaf_diagnostic.py` and `tests/test_llm.py`.
