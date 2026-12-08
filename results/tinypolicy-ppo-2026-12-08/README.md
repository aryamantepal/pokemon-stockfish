# Tiny policy, first PPO self-play run (#178, part of #171)

PPO fine-tuning of the best behaviour-cloning checkpoint (`tinypolicy-reg-d03-wd03`, dropout 0.3, weight decay 0.03, best held-out agreement 60.2%) on the local runner, 2026-12-08. Code: `agents/tinypolicy/ppo.py`, tests: `tests/test_tinypolicy_ppo.py`.

## Design

- Each iteration plays 64 battles on `arena/local.py` in two worker processes. The rollout agent runs inside the worker that plays the battle, samples a legal slot from its softmax, and keeps (encoded state, slot, log-prob, value logit) from that same forward pass. The only reward is the outcome (win 1, draw 0.5, loss 0).
- Opponents: Mewtwo 30%, Alakazam 15%, Rampardos 10%, and 45% a frozen checkpoint drawn uniformly from the population. The population starts as the BC start point and gains a snapshot of the policy every 8 iterations. Checkpoint opponents sample from their policy.
- Update: clipped PPO (clip 0.2, 4 epochs, minibatch 256, AdamW lr 1e-4, early stop at mean approximate KL 0.03), GAE with lambda 0.95 and no discounting on the win-probability scale (the value head is the logit of that probability, fitted with binary cross-entropy), a KL penalty to the frozen BC policy (coefficient 0.05, full KL over legal slots), entropy bonus 0.003. The first 2 iterations fit only the critic, because the BC value head's cross-entropy on the new data was 1.4.
- The update runs the network in eval mode. The BC checkpoint has dropout 0.3, and with dropout on the first version had a ratio far from 1 before any step (approximate KL 0.09 at lr 1e-5); there is a test for it.

## Throughput

`python -m agents.tinypolicy.ppo --bench 16 --workers 2`, 2 workers, load average 8 to 13 (`throughput.txt`):

| opponent | battles a minute | decisions a battle |
|---|---|---|
| Mewtwo | 19 | 28 |
| Alakazam | 694 | 30 |
| Rampardos | 857 | 25 |
| a checkpoint | 561 | 28 |

Mewtwo is the whole cost: about 3 s a battle on one worker against 0.1 s for the rest. The policy's own decisions are not measurable next to the simulator. At the 30% Mewtwo share an iteration of 64 battles took about 70 s. Mewtwo fell back to the fast sim in some of these battles because of the load.

## Short run

80 iterations, 5,120 battles, 93 minutes (`train.out`, `train-metrics.jsonl`, `curve.txt`). Score of the sampling policy in its own rollouts, by blocks of 10 iterations:

| iterations | Mewtwo | Alakazam | Rampardos | checkpoints | KL to BC |
|---|---|---|---|---|---|
| 1-10 | 0.19 | 0.45 | 0.80 | 0.52 | 0.08 |
| 11-20 | 0.15 | 0.43 | 0.82 | 0.48 | 0.18 |
| 21-30 | 0.15 | 0.43 | 0.88 | 0.55 | 0.25 |
| 31-40 | 0.18 | 0.45 | 0.86 | 0.50 | 0.29 |
| 41-50 | 0.20 | 0.44 | 0.87 | 0.48 | 0.32 |
| 51-60 | 0.17 | 0.41 | 0.94 | 0.51 | 0.30 |
| 61-70 | 0.17 | 0.46 | 0.89 | 0.47 | 0.32 |
| 71-80 | 0.21 | 0.46 | 0.82 | 0.47 | 0.34 |

Entropy fell from 0.84 to 0.67. The training win rates are flat within their noise (about 190 Mewtwo battles a block, so plus or minus 5 points).

## Evaluation

The final policy (`last.pt`, playing its best slot as `agents/tinypolicy/agent.py` does) and the BC start point, on the same seeds (base 173000, `--engine local`, 2 workers), compared with `arena.paired` (`paired-*.txt`). A is PPO, B is the BC start.

| opponent | PPO | BC start | PPO minus BC (95%) | McNemar p |
|---|---|---|---|---|
| Mewtwo, 500 | 109 (21.8%) | 117 (23.4%) | -1.6 points (-6.3 to +3.1) | 0.56 |
| Alakazam, 300 | 151 (50.3%) | 163 (54.3%) | -4.0 points (-10.7 to +2.7) | 0.28 |
| Rampardos, 300 | 267 (89.0%) | 270 (90.0%) | -1.0 points (-5.4 to +3.4) | 0.77 |

Mewtwo fell back to the fast sim on 136 decisions in the PPO run and 44 in the BC run (the load differed), so the Mewtwo rows are not exactly the same opponent. The BC start scored 23.4% here against 18.6% for the first BC checkpoint in `results/tinypolicy-bc-2026-12-06/` (a different checkpoint, same seeds).

## What it says

The loop works and is fast enough: the policy is not the bottleneck, and 5,000 battles take 1.5 hours with two workers. This short run did not help. No gain against Mewtwo (-1.6 points, p = 0.56), and the point estimates against Alakazam and Rampardos are lower too, within noise, so there is no sign of forgetting beyond noise but no gain either. The policy moved (KL to BC 0.34, entropy down) without its win rate moving.

Likely reasons, none tested: about 150,000 decisions is little signal for a 2M-parameter network against a 20% win rate and a sparse outcome reward; the value head was poorly calibrated at the start and the shared trunk is a noisy critic; the sampling policy trains against Mewtwo at about 17% so most Mewtwo episodes are losses with little contrast between actions. Options for a longer run: a lower-variance reward (HP and faint differences as shaping), a larger Mewtwo share, a separate value network, more battles per iteration. A long run waits for the maintainer.

## Reproduce

```bash
export LANGFUSE_HOST=
python -m agents.tinypolicy.ppo --init checkpoints/tinypolicy-reg-d03-wd03/best.pt --out checkpoints/tinypolicy-ppo-short \
  --iterations 80 --battles 64 --workers 2 --snapshot-every 8
TINYPOLICY_CHECKPOINT=checkpoints/tinypolicy-ppo-short/last.pt python -m arena.run --challenger agents/tinypolicy/agent.py \
  --benchmark v1-search --matches 500 --engine local --workers 2 --seed 173000 --results-jsonl ppo-vs-mewtwo.jsonl
```
