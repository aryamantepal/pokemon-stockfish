# TinyPolicy PPO 2×2 Ablation: Potential-Based Reward Shaping × Separate Critic

Controlled 3-seed, 2×2 factorial experiment testing the two untested hypotheses noted in [`../tinypolicy-ppo-long-2026-12-09/README.md`](../tinypolicy-ppo-long-2026-12-09/README.md):

1. **Reward formulation (`sparse` vs `shaped`)**: terminal outcome only (`+1` win, `0` draw, `-1` loss, $\gamma = 0.99$) vs potential-based reward shaping (Ng, Harada & Russell 1999) $F(s_t, s_{t+1}) = \gamma \Phi(s_{t+1}) - \Phi(s_t)$ with terminal potential $\Phi(s_T) = 0$ over visible HP fraction (0.60), alive Pokémon count (0.30), and major status difference (0.05). Because $\Phi(s_0) = 0$ at battle start and $\Phi(s_T) = 0$ at termination, discounted shaping rewards telescope exactly to zero while giving per-turn credit assignment.
2. **Critic architecture (`shared` vs `separate`)**: shared 2.1M Transformer trunk outputting both policy logits and scalar value vs a decoupled 2.1M Transformer critic with its own AdamW optimizer (inference in `agents/tinypolicy/agent.py` still uses only the 2.1M actor at ~2 ms/decision).

Code: `agents/tinypolicy/ppo.py`, `scripts/run_ppo_ablation.py`, `scripts/plot_ppo_ablation.py`, `scripts/verify_showdown_server.py`, tests: `tests/test_tinypolicy_ppo.py` (17 passed).

## Experimental Protocol

- **Base commit / machine**: branched off `5702131` (`main`), Apple M5 (10 CPU cores, 24 GB unified RAM), PyTorch 2.16.0 on Apple Silicon MPS (`--device mps`) for Transformer PPO updates and 8 CPU rollout workers running Showdown's local `BattleStream` (`arena/local.py`, Showdown commit `3a766f2cfb`, `poke-env==0.17.0`).
- **Training**: `TinyPolicyNet` (2.1M params, `dropout=0.0`) trained **from scratch** (`--from-scratch`, `--kl-coef 0.0`) for **50 iterations × 64 battles = 3,200 real Gen 9 Random Battles** per run (~90,000 decisions, `lr=3e-4`, `epochs=4`, `minibatch=256`, `gamma=0.99`, `gae_lambda=0.95`, `entropy_coef=0.01`, `target_kl=0.05`, `critic_warmup=1`, `snapshot_every=5`).
- **Opponent mix during training**: 15% Magikarp (`random`), 25% Rampardos (`max-power`), 30% Alakazam (`v0-heuristic`), and 30% self-play population snapshots. Mewtwo (`v1-search`) is **strictly held out** from training.
- **Paired seeds**: 3 seeds (`240100`, `240200`, `240300`). Within each seed, all four arms start from identical actor weights and play identical training battle seeds.
- **Paired evaluation (`--engine local`, held-out seed base `250000`)**: greedy policy (`agents/tinypolicy/agent.py`) evaluated on 200 paired battles per seed (600 pooled per arm) against Magikarp, Rampardos, and Alakazam, 50 paired battles per seed (150 pooled per arm) against held-out Mewtwo, plus a 600-battle pooled head-to-head round-robin (200/seed) across all 6 pairs of arms. Zero timeouts, zero exceptions, and zero challenger fallbacks across all runs.

## Pooled Evaluation Results (3 Seeds Paired)

| Agent / Arm | Magikarp (`random`, n=600) | Rampardos (`max-power`, n=600) | Alakazam (`v0-heuristic`, n=600) | Mewtwo* (`v1-search`, n=150) | Mean Latency |
|---|---|---|---|---|---|
| `baseline-random` (n=200 / 50) | 45.5% (38.8–52.4%) | 9.5% (6.2–14.4%) | 1.5% (0.5–4.3%) | 0.0% (0.0–7.1%) | 0.15 ms |
| `baseline-max-power` (n=200 / 50) | 91.0% (86.2–94.2%) | 47.0% (40.2–53.9%) | 11.0% (7.4–16.1%) | 4.0% (1.1–13.5%) | 0.24 ms |
| `baseline-v0-heuristic` (n=200 / 50) | 98.0% (95.0–99.2%) | 86.5% (81.1–90.6%) | 51.5% (44.6–58.3%) | 22.0% (12.8–35.2%) | 0.20 ms |
| `sparse-shared` | 79.3% (75.9–82.4%) [SD 6.3] | 17.8% (15.0–21.1%) [SD 7.1] | 3.3% (2.2–5.1%) [SD 0.7] | 0.7% (0.1–3.7%) | 1.95 ms |
| `sparse-separate` | 69.5% (65.7–73.1%) [SD 19.3] | 18.7% (15.8–22.0%) [SD 14.5] | 4.3% (3.0–6.3%) [SD 4.5] | 0.0% (0.0–2.5%) | 1.93 ms |
| `shaped-shared` | 86.5% (83.5–89.0%) [SD 3.9] | 33.5% (29.8–37.4%) [SD 6.7] | 6.8% (5.1–9.1%) [SD 3.8] | 0.0% (0.0–2.5%) | 1.93 ms |
| **`shaped-separate`** | **87.8% (85.0–90.2%) [SD 2.5]** | **35.5% (31.8–39.4%) [SD 1.8]** | **9.0% (7.0–11.6%) [SD 2.8]** | 0.0% (0.0–2.5%) | 1.97 ms |

*95% Wilson intervals in parentheses; cross-seed SD across the 3 seeds in brackets. Held-out Mewtwo had 6–16 `no_known_opponent` fast-sim fallbacks per 150 battles across arms.*

![Paired Showdown Evaluation Comparison](figures/eval_comparison.svg)

## Paired Comparisons (McNemar Exact Test, Pooled Across 3 Seeds)

| Comparison | vs Magikarp (n=600) | vs Rampardos (n=600) | vs Alakazam (n=600) |
|---|---|---|---|
| `shaped-separate` − `sparse-shared` | **+8.50 pp** (p = 7.1e-5) | **+17.67 pp** (p = 5.1e-13) | **+5.75 pp** (p = 7.7e-6) |
| `shaped-shared` − `sparse-shared` | **+7.17 pp** (p = 8.8e-4) | **+15.67 pp** (p = 4.2e-12) | **+3.58 pp** (p = 3.8e-3) |
| `sparse-separate` − `sparse-shared` | **−9.83 pp** (p = 6.4e-5) | +0.83 pp (p = 0.75) | +1.08 pp (p = 0.36) |
| `shaped-separate` − `shaped-shared` | +1.33 pp (p = 0.53) | +2.00 pp (p = 0.47) | +2.17 pp (p = 0.17) |
| `shaped-separate` − `sparse-separate` | **+18.33 pp** (p = 9.4e-15) | **+16.83 pp** (p = 2.8e-12) | **+4.67 pp** (p = 7.6e-4) |

## 2×2 Factorial Main Effects and Interaction

| Opponent | Reward Shaping Main Effect | Separate Critic Main Effect | Shaping × Critic Interaction |
|---|---|---|---|
| Magikarp (`random`) | **+12.75 pp** | −4.25 pp | **+11.16 pp** |
| Rampardos (`max-power`) | **+16.25 pp** | +1.42 pp | +1.16 pp |
| Alakazam (`v0-heuristic`) | **+4.12 pp** | +1.62 pp | +1.09 pp |
| Mewtwo* (`v1-search`) | −0.34 pp | −0.34 pp | +0.67 pp |

## Head-to-Head Round-Robin (600 Paired Battles per Pair)

| Matchup (Row vs Column) | Row Score (95% Wilson) | W / L / D | Avg Turns |
|---|---|---|---|
| `shaped-separate` vs `sparse-separate` | **75.8%** (72.1–78.9%) | 449 / 140 / 11 | 55.0 |
| `shaped-separate` vs `sparse-shared` | **70.1%** (66.2–73.5%) | 415 / 174 / 11 | 56.1 |
| `shaped-shared` vs `sparse-separate` | **72.1%** (68.3–75.4%) | 416 / 151 / 33 | 90.7 |
| `shaped-shared` vs `sparse-shared` | **67.9%** (64.2–71.6%) | 396 / 181 / 23 | 74.2 |
| `shaped-separate` vs `shaped-shared` | 51.0% (47.0–55.0%) | 303 / 291 / 6 | 42.7 |
| `sparse-shared` vs `sparse-separate` | **57.0%** (53.0–60.9%) | 311 / 227 / 62 | **146.0** |

![2x2 Factorial Effects and Head-to-Head Matrix](figures/factorial_and_h2h.svg)

![3-Seed Learning Curves](figures/learning_curves.svg)

## Live Local Pokémon Showdown Server Verification (`--engine showdown` via `poke-env`)

Verified Seed 1 checkpoints (`shaped-separate` vs `sparse-shared`) over live websockets (`ws://localhost:8000/showdown/websocket`) via `scripts/verify_showdown_server.py` (20 battles per opponent, 0 timeouts, 1.20–1.29 ms/decision):

| Arm (Seed 1) | vs Magikarp | vs Rampardos | vs Alakazam |
|---|---|---|---|
| `shaped-separate` | **18/20 (90.0%)** | **7/20 (35.0%)** | **3/20 (15.0%)** |
| `sparse-shared` | 13/20 (65.0%) | 2/20 (10.0%) | 0/20 (0.0%) |

Live Showdown server win rates match `--engine local` within sampling noise (`85.5%`, `37.0%`, `8.5%` for `shaped-separate` seed 1; `75.0%`, `11.5%`, `2.8%` for `sparse-shared` seed 1).

## What It Says

1. **Potential-based reward shaping is the dominant driver of RL learning.** Across all 3 seeds and all fast opponents, dense PBRS delivers large, highly significant gains (`+12.8 pp` vs Magikarp, `+16.3 pp` vs Rampardos, `+4.1 pp` vs Alakazam) and wins **68–76%** head-to-head against sparse-outcome PPO.
2. **Critic decoupling interacts strongly with reward density.** Separating the critic *without* shaping (`sparse-separate`) suffered severe seed instability (Seed 2 collapsed to 48.5% vs Magikarp and 4.5% vs Rampardos, SD 14.5–19.3 pp), likely because a shared trunk benefits from value-target auxiliary gradients when reward is sparse. Paired *with* potential-based shaping, `shaped-separate` achieved the highest pooled score on every fast opponent and the tightest cross-seed variance (SD 1.8 pp vs Rampardos, 2.5 pp vs Magikarp), though its direct edge over `shaped-shared` (+1.3 to +2.2 pp; 51.0% H2H) is within 600-battle noise.
3. **Shaping eliminates sparse-PPO passive switching loops.** In head-to-head play, `sparse-shared` vs `sparse-separate` drew **62 of 600 battles (10.3%)** and averaged **146.0 turns**, whereas `shaped-shared` vs `shaped-separate` drew only **6 of 600 (1.0%)** and averaged **42.7 turns**.
4. **3,200 battles from scratch remains well below heuristic and search ceilings.** Even `shaped-separate` (9.0% vs Alakazam, 0/150 vs held-out Mewtwo) trails Rampardos (11.0% vs Alakazam) and Alakazam (86.5% vs Rampardos, 22.0% vs Mewtwo). Next steps are applying `--reward-mode shaped --separate-critic` to **BC-initialized PPO** (`#178` follow-up) and scaling beyond 3,200 battles with curriculum schedules.

## Reproduce

```bash
scripts/setup_showdown.sh
python scripts/run_ppo_ablation.py --seeds 0 1 2 --iterations 50 --battles 64 --workers 8 --device mps \
    --lr 3e-4 --minibatch 256 --mewtwo-matches 50 --fast-matches 200 --h2h-matches 200
python scripts/plot_ppo_ablation.py --seeds 0 1 2
python scripts/verify_showdown_server.py \
    --checkpoints shaped-separate=checkpoints/ppo-ablation-2x2/shaped-separate-seed1/last.pt \
                  sparse-shared=checkpoints/ppo-ablation-2x2/sparse-shared-seed1/last.pt \
    --opponents random max-power v0-heuristic --matches 20
```
