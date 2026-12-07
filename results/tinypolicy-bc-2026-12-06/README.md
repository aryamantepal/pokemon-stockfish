# Tiny policy, first behaviour-cloning run (#171)

A 2.1M-parameter policy (8.5 MB, no search, no LLM) trained to copy Mewtwo, then played against Mewtwo on the same 500 seeds as Alakazam and Mewtwo itself. Main at `4b366c6`, 2026-12-06.

## Data (phase 2)

Recorded with `--log-decisions` and `--log-sides both` on the local runner (`data/decisions/`, gitignored):

| run | battles | result |
|---|---|---|
| Mewtwo vs Alakazam, seed 172000, 4 workers | 1,000 | Mewtwo won 801 (80.1%), 0 timeouts, 1 fallback, 25 min |
| Mewtwo self-play, seed 171000, 2 workers | 2,000 | 0 timeouts, 0 fallbacks, 2 h 35 min |

Training used Mewtwo's decisions only: 150,141 of 178,003 logged lines (the rest are Alakazam's).

## Training

```bash
python -m agents.tinypolicy.train --data data/decisions/mewtwo-self data/decisions/mewtwo-alakazam \
  --agents SearchBot-v1 --cache data/decisions/mewtwo.npz --out checkpoints/tinypolicy --epochs 20 --device mps
```

3,000 battles split by battle: 135,129 training and 15,012 held-out decisions. 19 s an epoch on MPS. The best held-out agreement with Mewtwo was **55.6%** at epoch 6, against 17.9% for a random legal choice. After that it overfits: training agreement reaches 97.9% while held-out agreement falls to 50.5% (`train.out`, `train-metrics.jsonl`). The evaluation uses the epoch-6 checkpoint (`best.pt`). Mewtwo samples, so it does not always pick the same action in the same position, and agreement can't reach 100%.

## Evaluation (phase 3)

Each challenger against Mewtwo, 500 battles, seed 173000, `--engine local`. The same seed gives the same teams at the same battle index, so the runs are compared battle by battle (`arena.paired`, `paired.txt`).

| challenger vs Mewtwo | wins | 95% Wilson | time a decision |
|---|---|---|---|
| Tiny policy | 93 (18.6%) | 15.4% to 22.2% | 1.9 ms mean, 28 ms max |
| Alakazam (heuristic) | 91 (18.2%) | 15.1% to 21.8% | 0.5 ms |
| Mewtwo | 247 (49.4%) | 45.0% to 53.8% | 222 ms |

- **Tiny policy minus Alakazam:** +0.4 points, 95% −4.0 to +4.8. The tiny policy won 65 battles Alakazam lost, and lost 63 that Alakazam won (McNemar p = 0.93). No measured difference.
- **Tiny policy minus Mewtwo:** −30.8 points, 95% −36.2 to −25.4 (p = 2e-25).

The mirror had 596 Mewtwo fast-sim fallbacks across both sides, from its own slow-round rule (load average 4 to 6). They hit both sides of the mirror alike.

## What it says

The first BC model plays at heuristic strength in one forward pass, well short of its teacher. It agrees with Mewtwo on about half of decisions and overfits after 6 epochs on 3,000 battles. The cheapest next steps, in order: more teacher data (10,000 to 20,000 battles), dropout or weight decay, and choosing the checkpoint by win rate instead of agreement. Self-play RL comes after those.
