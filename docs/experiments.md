# Experiments that did not ship

What was tried to make Arceus and the small policy stronger, and why none of it is in the hosted bots. Gaps are in win-rate points against Mewtwo, paired on the same battle seeds unless a row says otherwise, with McNemar's p. From #211 on, the bar was set before each run: at least +3 points with p < 0.05.

One search change cleared the bar and shipped: deepening 4 of our actions against 3 replies instead of 2 and 2 won 542 of 1,000 against 494 (+4.8, p = 0.020; [#230](https://github.com/aryamantepal/pokemon-stockfish/pull/230)).

Branches are kept, not merged. A result linked to a branch has its write-up and per-battle files there.

## Arceus: what it knows about the opponent

| Experiment | Gap | p | Outcome | Write-up |
|---|---|---|---|---|
| True opponent sets: Arceus is told the real set of every Pokémon it has seen | +5.2 (500 seeds) | 0.074 | Misses the bar. Even perfect set knowledge was not shown to help, so a predictor has little room | [`oracle-set-test`](https://github.com/aryamantepal/pokemon-stockfish/blob/oracle-set-test/results/oracle-sets/README.md), [#213](https://github.com/aryamantepal/pokemon-stockfish/pull/213) |
| Set predictor: play the likeliest set, not one random draw | No battles | | Missed its offline gate of +3 points on both items and unrevealed moves: +2.8 and +1.5. The current sampler already draws from close to the right odds | [`opponent-set-prediction`](https://github.com/aryamantepal/pokemon-stockfish/blob/opponent-set-prediction/results/opponent-sets/README.md), [#229](https://github.com/aryamantepal/pokemon-stockfish/pull/229) |
| Set filters: rule sets out from damage rolls and item events | No battles | | Offline: items +1.8 points, whole set +0.5 | [`setpred-filters`](https://github.com/aryamantepal/pokemon-stockfish/blob/setpred-filters/results/setpred-filters/README.md), [#214](https://github.com/aryamantepal/pokemon-stockfish/pull/214) |

## Arceus: how it scores a position

| Experiment | Gap | p | Outcome | Write-up |
|---|---|---|---|---|
| Value net as the leaf score | -5.5 (200 seeds) | 0.27 | Better than the hand-written score at calling winners offline, but nearly all of that came from counting unseen Pokémon, which shifts every move of a decision by the same amount | [`value-net-step3-procs`](https://github.com/aryamantepal/pokemon-stockfish/tree/value-net-step3-procs/results/value-net-step3-procs-2026-12-12), [#209](https://github.com/aryamantepal/pokemon-stockfish/pull/209), [#202](https://github.com/aryamantepal/pokemon-stockfish/pull/202) |
| Value net move ranking: a net picks which moves get the second turn | +2.4 (500 seeds) | 0.43 | Not stronger | [`value-net-v1-run`](https://github.com/aryamantepal/pokemon-stockfish/blob/value-net-v1-run/results/rank-v1/README.md), [#211](https://github.com/aryamantepal/pokemon-stockfish/pull/211) |
| Unseen matchup: score our team against Pokémon the opponent may still hold | +2.4 (500 seeds) | 0.42 | Not stronger, and the term predicted nothing offline | [`leaf-unseen-matchup`](https://github.com/aryamantepal/pokemon-stockfish/blob/leaf-unseen-matchup/results/leaf-unseen-matchup/README.md), [#222](https://github.com/aryamantepal/pokemon-stockfish/pull/222) |
| Fitted linear: nine evaluation weights fitted to battle outcomes | -1.2 (500 seeds) | 0.71 | Every leaf of a decision gets the same label, so the fit cannot learn which leaf is better | [`leaf-fitted-linear`](https://github.com/aryamantepal/pokemon-stockfish/blob/leaf-fitted-linear/results/leaf-fitted-linear/README.md), [#223](https://github.com/aryamantepal/pokemon-stockfish/pull/223) |
| Rollouts: play leaves out 4 more turns with Alakazam's policy | -1.6 (500 seeds) | 0.63 | Not stronger, and slow enough to miss the 10 s clock 27 times | [`leaf-rollout`](https://github.com/aryamantepal/pokemon-stockfish/blob/leaf-rollout/results/leaf-rollout/README.md), [#227](https://github.com/aryamantepal/pokemon-stockfish/pull/227) |
| LLM leaf scorer, depth 1, not paired | 0 of 15 (DeepSeek chat) and 1 of 8 (DeepSeek v4 pro), against 57 of 100 with no LLM | | A model's repeated scores for one position vary by more than the gap between the best two moves | [`llm-leaf-failure.md`](llm-leaf-failure.md) |

## Arceus and Mewtwo: how they search

| Experiment | Gap | p | Outcome | Write-up |
|---|---|---|---|---|
| Nash root in Arceus: solve the turn as a simultaneous-move game | +2.0 (300 seeds) | 0.66 | Not stronger | [`arceus-nash-2026-12-07`](../results/arceus-nash-2026-12-07/README.md), [#188](https://github.com/aryamantepal/pokemon-stockfish/pull/188) |
| Nash root in Mewtwo | -3.6 (1,000 seeds) | 0.097 | Points the wrong way | [`mewtwo-nash-2026-12-08`](../results/mewtwo-nash-2026-12-08/README.md), [#190](https://github.com/aryamantepal/pokemon-stockfish/pull/190) |
| More simulations per pair: 2x and 4x | -1.2 and -4.0 (500 seeds) | 0.73 and 0.18 | Not stronger. The 4x run broke down near its end; on its clean battles it was level (-0.2) | [`search-budget`](https://github.com/aryamantepal/pokemon-stockfish/blob/search-budget/results/search-budget/README.md), [#215](https://github.com/aryamantepal/pokemon-stockfish/pull/215) |

## Decision models: an API model picks the move, no search

Win rates over 100 battles, not gaps against Mewtwo's own score. Details in [`decision-models.md`](decision-models.md).

| Experiment | Result | p | Outcome | Write-up |
|---|---|---|---|---|
| Gemini Decision 2 and Jev score each legal action; options are bare names or carry our damage calculator's facts | Against Alakazam, bare then annotated: Gemini 55% and 70%, Jev 12% and 44%. Gemini annotated: 36% against Mewtwo, 68% against Jev, 72% against Porimon | Annotated v bare: 0.03 (Gemini), 4.4e-07 (Jev) | The facts help both models. Gemini beats Alakazam but loses to Mewtwo, which uses no model | [`gemini2-followup-2026-12-21`](../results/gemini2-followup-2026-12-21/README.md), [`gemini2-alakazam`](../results/gemini2-alakazam-2026-12-21/README.md), [`jev-alakazam`](../results/jev-alakazam-2026-12-21/README.md), [#233](https://github.com/aryamantepal/pokemon-stockfish/pull/233) |

## TinyPolicy: 2.1M parameters, no search

Win rates against Mewtwo over 500 battles. The same checkpoint scored 34.2% and 30.2% on the same seeds on two days, so gaps of about 4 points are noise.

| Experiment | Result | p | Outcome | Write-up |
|---|---|---|---|---|
| Behaviour cloning on 3,000 battles | 18.6% | 0.93 v Alakazam | Level with Alakazam (18.2%) | [`tinypolicy-bc-2026-12-06`](../results/tinypolicy-bc-2026-12-06/README.md) |
| Behaviour cloning on 15,000, then about 24,000 battles | 30.2%, then 29.8% (Mewtwo as teacher) and 31.0% (Mewtwo and Arceus) | 0.94 and 0.82 v 15,000 | More data helped up to 15,000 battles and then stopped. Still well short of Mewtwo | [`tinypolicy-bc-more-data-2026-12-09`](../results/tinypolicy-bc-more-data-2026-12-09/README.md) |
| Offline RL: advantage-weighted, return-weighted and filtered cloning | 28.8%, 29.4% and 26.8%, against 34.2% for plain cloning | 0.034, 0.076 and 0.006 | All worse than plain cloning; only the filtered gap is clearly beyond noise | [`tinypolicy-offline-rl-2026-12-08`](../results/tinypolicy-offline-rl-2026-12-08/README.md) |
| PPO self-play, 300 iterations | 29.0%, against 30.2% for its starting point | 0.7 | No gain | [`tinypolicy-ppo-long-2026-12-09`](../results/tinypolicy-ppo-long-2026-12-09/README.md) |
