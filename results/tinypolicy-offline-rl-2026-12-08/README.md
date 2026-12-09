# Tiny policy: offline RL on the decision logs, against plain BC (part of #176, #171)

The 2.1M-parameter policy trained three ways that use the battle outcome (advantage-weighted, return-weighted and filtered behaviour cloning), against plain BC on the same data, then each played 500 battles against Mewtwo on the paired seeds of the first BC run (seed base 173000). Main at `34ccf20` plus this branch, 2026-12-08.

## Result

Offline RL did not help. All three variants play worse than plain BC on the same data, by 5 to 7 points.

**Correction, 2026-12-09:** the same plain-BC checkpoint, played again on the same 500 seeds, won 151 (30.2%), 4.0 points below this run's 171 (`results/tinypolicy-bc-more-data-2026-12-09/`). Runs of 500 battles vary by about that much, so 34.2% was probably a good draw. Only `filter`'s gap (−7.4, p = 0.006) is clearly beyond noise. `awbc` and `return` are within noise of plain BC.

| challenger vs Mewtwo (500 battles, seed 173000) | wins | 95% Wilson | minus plain BC (paired) | McNemar p |
|---|---|---|---|---|
| Plain BC, 15,000 battles | 171 (34.2%) | 30.2% to 38.5% | | |
| Advantage-weighted BC (`awbc`) | 144 (28.8%) | 25.0% to 32.9% | -5.4 (-10.2 to -0.6) | 0.034 |
| Return-weighted BC (`return`, no value net) | 147 (29.4%) | 25.6% to 33.5% | -4.8 (-9.9 to +0.3) | 0.076 |
| Filtered BC (`filter`, winners' decisions only) | 134 (26.8%) | 23.1% to 30.8% | -7.4 (-12.5 to -2.3) | 0.006 |
| Alakazam (control, same seeds, same session) | 92 (18.4%) | 15.2% to 22.0% | plain BC is +15.8 (+11.0 to +20.6) | 5e-10 |

The three variants are each 8 to 11 points above Alakazam (p < 0.001). Every arm played at the same time, one worker each, with a load average of 8.6 at the start and 3.4 at the end (`load-start.txt`, `load-end.txt`). Mewtwo fell back to the fast sim in 4 battles each for `awbc`, `return` and Alakazam (33, 15 and 21 decisions) and in none for plain BC and `filter` (`paired.txt`, the `.jsonl` files). No timeouts, no challenger fallbacks. The tiny policy takes 2.9 ms a decision as the runner measures it.

The largest change since the first BC run came from data, not from RL. The first run (3,000 battles, 150,141 decisions) won 93 of 500 (18.6%), the same as Alakazam. Plain BC on 15,000 battles (898,264 decisions, the 12,000 new self-play battles added) won 171 of 500: **+15.6 points over the first run** on the same seeds (+10.9 to +20.3, p = 4e-10), and +15.8 over Alakazam. Held-out agreement with Mewtwo went from 60.2% to 65.4%. The tiny policy is now 15.8 points behind Mewtwo's own 49.4% on these seeds (first run's mirror, `results/tinypolicy-bc-2026-12-06/`), not 30.8.

## What was built

`agents/tinypolicy/offline_rl.py`, behind `python -m agents.tinypolicy.train --offline-rl {awbc,return,filter}`:

- **Returns.** Each decision gets its battle's outcome, +1 for a win and -1 for a loss, optionally times `--gamma` per turn left (`turn` and `length` are now kept in the example cache; caches from before this change still load but cannot discount).
- **Value baseline.** The value head of the BC network memorises its training battles (training accuracy 99.6%, held-out 62.5%, held-out cross-entropy 1.98 against 0.69 for a constant), so using it for `A = G - V(s)` would zero every training advantage. Instead the training battles are split in two folds by hash, a value-only network is trained on each fold and predicts the other, at the epoch with the lowest loss on the fold it predicts. `V` is therefore always a held-out estimate.
- **Weights.** `awbc`: `exp((G - V)/beta)`. `return`: `exp(G/beta)`, no value net. `filter`: 1 for decisions of battles Mewtwo won, 0 for the rest. Weights are clipped at 20 and scaled to mean 1 over the training decisions. `beta` was 0.5 for all runs, `gamma` 1, and not tuned.
- **Training.** The weight multiplies each decision's policy cross-entropy; everything else (dropout 0.3, weight decay 0.3, 10 epochs, lr 3e-4, batch 256, same seed and the same 90/10 split by battle) is the plain BC recipe. The checkpoint with the lowest weighted held-out loss is kept for weighted runs and the best held-out agreement for plain BC. The model and agent API are untouched.

## Training numbers

15,000 battles (`mewtwo-self`, `mewtwo-alakazam`, `mewtwo-self2`; Mewtwo's decisions only): 806,178 training and 92,086 held-out decisions, 4 to 5 minutes an epoch with two runs sharing the GPU.

| arm | held-out top-1 | choices only | weights: share of examples that carry the weight, mean weight on won / lost battles |
|---|---|---|---|
| Plain BC | 65.4% | 64.5% | |
| `awbc` | 62.0% | 61.0% | 0.29, 1.93 / 0.11 |
| `return` | 63.2% | 62.2% | 0.51, 2.00 / 0.04 |
| `filter` | 63.3% | 62.4% | 0.49, 2.04 / 0.00 |

Held-out agreement is lower for the weighted arms by construction: they are asked to imitate Mewtwo's winning decisions, not all of them. Random legal choice scores 18.0%.

The cross-fitted value network: held-out cross-entropy 0.656 against 0.693 for always predicting the base rate, held-out accuracy 66.5% on the training folds and 68.6% on the validation battles. Each fold's best epoch was the first. That is a weak signal. It beats the base rate by a little, so `awbc` weights stay close to a win filter (mean weight 1.93 on won battles and 0.11 on lost ones).

On the first 3,000 battles the value network could not beat the base rate at all (held-out cross-entropy 0.919 against 0.691 for the base rate, even at its first epoch), so `awbc` there reduced to a noisy win filter. The 3,000-battle arms were trained (`train-3k-*.out`, held-out top-1 `awbc` 54.1%, `filter` 58.4%, `return` 58.5%, plain BC 60.1%) but not played.

## Why it probably did not help

Mewtwo plays Mewtwo in 14,000 of the 15,000 battles, so the teacher's win or loss is close to a coin flip decided by the teams (random battles) and by the rolls, not by any one decision. A decision from a winning battle is rarely better than the same decision from a losing one: the outcome carries little information about single moves, and a battle of 25 to 30 turns has 60 decisions that share one label. Weighting by it mostly throws data away (the effective share of examples drops to 29 to 51%), and plain BC at 898k decisions is still data-limited (agreement rose 5 points between 150k and 898k decisions, and the win rate nearly doubled). Metamon's recipes work on millions of human trajectories with a learned critic over many actions per state; our critic sees one noisy label per battle. What this run cannot say: whether a better value network (per-turn targets, a TD critic, more battles), a smaller `beta` or a discount would help, since only one setting of each was tried.

The result points the other way: more teacher data. Every battle added so far helped more than reweighting the ones we had.

## Reproducing

```bash
python -m agents.tinypolicy.train --data data/decisions/mewtwo-self data/decisions/mewtwo-alakazam data/decisions/mewtwo-self2 \
    --agents SearchBot-v1 --cache data/decisions/mewtwo-v3.npz --out checkpoints/tinypolicy-full-awbc --epochs 10 \
    --dropout 0.3 --weight-decay 0.3 --device mps --offline-rl awbc --beta 0.5 --value-cache data/decisions/value-full.npz
# plain BC: drop the three --offline-rl options; return and filter: --offline-rl return|filter
export TINYPOLICY_CHECKPOINT=checkpoints/tinypolicy-full-awbc/best.pt LANGFUSE_HOST=
python -m arena.run --challenger agents/tinypolicy/agent.py --benchmark v1-search --matches 500 --engine local \
    --workers 1 --seed 173000 --results-jsonl results/tinypolicy-offline-rl-2026-12-08/awbc-vs-mewtwo.jsonl
python -m arena.paired results/tinypolicy-offline-rl-2026-12-08/awbc-vs-mewtwo.jsonl results/tinypolicy-offline-rl-2026-12-08/bc-vs-mewtwo.jsonl
```

Files here: `*-vs-mewtwo.jsonl` and `.out` (battles), `paired.txt` (comparisons), `train-full-*` (the 15,000-battle runs and per-epoch metrics), `train-3k-*` (the 3,000-battle runs), `load-*.txt`. Checkpoints and data stay out of git.
