# Tiny policy, long PPO run (#178, part of #171)

300 PPO iterations from the current best behaviour-cloning checkpoint (`tinypolicy-full-bc`, 15,000 battles, 65.4% held-out agreement), then 500 battles against Mewtwo on the paired seeds. Main at `38bf31a`, 2026-12-09, overnight. The loop and its settings are the ones in [`../tinypolicy-ppo-2026-12-08/`](../tinypolicy-ppo-2026-12-08/README.md), run almost 4 times as long from a stronger start.

## Result

No gain. The PPO policy won 145 of 500 against Mewtwo and its BC start 151 of 500 on the same seeds.

| challenger vs Mewtwo (500 battles, seed 173000) | wins | 95% Wilson |
|---|---|---|
| PPO, `tinypolicy-ppo-long/last.pt` | 145 (29.0%) | 25.2% to 33.1% |
| BC start, `tinypolicy-full-bc/best.pt` (run of 2026-12-09 in `../tinypolicy-bc-more-data-2026-12-09/`) | 151 (30.2%) | 26.3% to 34.4% |

PPO minus BC, paired: -1.2 points (-6.3 to +3.9). PPO won and BC lost 81 seeds, the reverse 87, McNemar p = 0.7 (`paired.txt`). That is inside the 4-point noise floor of a 500-battle run measured in the BC README. Mewtwo fell back to the fast sim in no evaluation battle, and the policy had no timeouts, exceptions or fallbacks.

## Training

300 iterations of 64 battles (19,200 battles), 2 rollout workers, a snapshot joining the population every 8 iterations, other settings at their defaults. 02:39 to 07:49, about 5 hours 10 minutes, load average 2 to 6 (`load-*.txt`). Mewtwo fell back to the fast sim on 9 decisions during training (`train.out`). Score of the sampling policy in its own rollouts, by blocks of 30 iterations (`train-metrics.jsonl`):

| iterations | Mewtwo | Alakazam | Rampardos | checkpoints | KL to BC | entropy |
|---|---|---|---|---|---|---|
| 1-30 | 0.19 | 0.48 | 0.88 | 0.49 | 0.15 | 0.77 |
| 31-60 | 0.27 | 0.54 | 0.91 | 0.49 | 0.22 | 0.74 |
| 61-90 | 0.24 | 0.51 | 0.93 | 0.52 | 0.27 | 0.72 |
| 91-120 | 0.23 | 0.50 | 0.88 | 0.49 | 0.29 | 0.67 |
| 121-150 | 0.23 | 0.52 | 0.89 | 0.52 | 0.29 | 0.66 |
| 151-180 | 0.23 | 0.54 | 0.88 | 0.53 | 0.30 | 0.65 |
| 181-210 | 0.21 | 0.50 | 0.86 | 0.50 | 0.31 | 0.68 |
| 211-240 | 0.23 | 0.52 | 0.88 | 0.51 | 0.33 | 0.66 |
| 241-270 | 0.23 | 0.52 | 0.86 | 0.53 | 0.34 | 0.60 |
| 271-300 | 0.23 | 0.54 | 0.90 | 0.54 | 0.35 | 0.62 |

Each block has about 575 Mewtwo battles, so a block's Mewtwo score is good to about plus or minus 3.5 points. After the first 30 iterations it is flat at 21% to 27%, while the KL to the BC policy keeps rising and entropy keeps falling. The sampling policy scores below the evaluation's 29% because it samples instead of playing its best slot.

## Play

From the evaluation battles (`eval.out`): the policy Terastallized in 478 of 500 battles, on turn 1 or 2 in 142 (28%), median turn 5. It made 1.51 voluntary switches a battle and 47 failed repeats (31 of them Protect).

## What it says

- Four times the iterations of the short run, from a stronger start, gave the same answer: PPO with the outcome as the only reward moves the policy (KL 0.35) without moving its win rate against Mewtwo. Both runs ended 1 to 2 points below their BC start, within noise.
- The short run's guesses still stand and none was tested here: the outcome reward is sparse against a 20% win rate, and the critic shares a trunk with the policy. A shaped reward (HP and faint differences) or a separate value network are the next things to try, or BC on a stronger teacher than Mewtwo.

## Reproduce

```bash
export LANGFUSE_HOST=
python -m agents.tinypolicy.ppo --init checkpoints/tinypolicy-full-bc/best.pt --out checkpoints/tinypolicy-ppo-long \
  --iterations 300 --battles 64 --workers 2 --snapshot-every 8
TINYPOLICY_CHECKPOINT=checkpoints/tinypolicy-ppo-long/last.pt python -m arena.run --challenger agents/tinypolicy/agent.py \
  --benchmark v1-search --matches 500 --engine local --workers 4 --seed 173000 --results-jsonl ppo-long-vs-mewtwo.jsonl
R=results/tinypolicy-ppo-long-2026-12-09
python -m arena.paired $R/ppo-long-vs-mewtwo.jsonl results/tinypolicy-bc-more-data-2026-12-09/best-vs-mewtwo.jsonl
```

Files here: `train.out`, `train-metrics.jsonl`, `eval.out`, `ppo-long-vs-mewtwo.jsonl`, `paired.txt`, `load-*.txt`. Checkpoints stay out of git.
