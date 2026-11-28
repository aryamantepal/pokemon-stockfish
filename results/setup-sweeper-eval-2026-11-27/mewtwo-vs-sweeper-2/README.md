# mewtwo-vs-sweeper-2

## Prediction (written before any battle was played)

new Mewtwo 4 to 8 points better than old against SetupSweeper; within 3 points of old against Alakazam

## Setup

- **Command:** `python -m arena.ab --name mewtwo-vs-sweeper-2 --out-dir results/setup-sweeper-eval-2026-11-27/mewtwo-vs-sweeper-2 --predict 'new Mewtwo 4 to 8 points better than old against SetupSweeper; within 3 points of old against Alakazam' --agent v1-search --control old=results/setup-sweeper-eval-2026-11-27/mewtwo_old.py --challenger new=v1-search --opponent agents/setup_sweeper/agent.py --screen-battles 100 --confirm-battles 200 --heldout v0-heuristic --heldout-battles 100 --engine local --workers 2 --timeout 0.5`
- **Commit:** `a2fe888e6849d512cdb959e6686717acbf92ef71`
- **Machine:** macOS-26.5.2-arm64-arm-64bit-Mach-O, Apple M5, 10 cores, 24 GB, load average at start 11.5 / 9.8 / 9.5
- **Started:** 2026-11-27 19:54:21 EST
- **Control:** old: agent results/setup-sweeper-eval-2026-11-27/mewtwo_old.py, (no env)
- **Challenger:** new: agent v1-search, (no env)
- **Opponent:** agents/setup_sweeper/agent.py
- **Engine:** local
- **Format:** gen9randombattle
- **Clock:** 0.5 s a decision
- **Battles:** 100 each in tier 1, 200 each in tier 2, 100 each against v0-heuristic
- **Drop rule:** tier 1 drops a challenger only if the upper 95% bound of (challenger - control) is below 0 points
- **Parallelism:** 2 workers per config

## Results

<!-- results:start -->
### Tier 1: screen, 100 battles each against agents/setup_sweeper/agent.py

| config | wins | n | Wilson 95% | vs control | z | p | mean / max decision | flags | fast-sim fallbacks |
|---|---|---|---|---|---|---|---|---|---|
| old | 53 | 100 | 53% (43-62%) | (control) | (control) | (control) | 47 ms / 839 ms | 5 timeouts, 5 random moves | MewtwoOld 2281 |
| new | 68 | 100 | 68% (58-76%) | +15.0 pts (+1.5 to +27.8) | 2.17 | 0.03 | 65 ms / 665 ms | 5 timeouts, 5 random moves | SearchBot-v1 2055 |

- **new:** advances

### Tier 2: confirm, 200 fresh battles each against agents/setup_sweeper/agent.py

| config | wins | n | Wilson 95% | vs control | z | p | mean / max decision | flags | fast-sim fallbacks |
|---|---|---|---|---|---|---|---|---|---|
| old | 156 | 200 | 78% (72-83%) | (control) | (control) | (control) | 194 ms / 509 ms | 3 timeouts, 3 random moves | MewtwoOld 458 |
| new | 167 | 200 | 84% (78-88%) | +5.5 pts (-2.3 to +13.2) | 1.40 | 0.16 | 193 ms / 542 ms | 4 timeouts, 4 random moves | SearchBot-v1 575 |

- **new:** no measured difference (+5.5 points, 95% interval -2.3 to +13.2).

### Held out: 100 battles each against v0-heuristic

Not tuned on, and decides nothing.

| config | wins | n | Wilson 95% | vs control | z | p | mean / max decision | flags | fast-sim fallbacks |
|---|---|---|---|---|---|---|---|---|---|
| old | 77 | 100 | 77% (68-84%) | (control) | (control) | (control) | 198 ms / 510 ms | 1 timeouts, 1 random moves | MewtwoOld 220 |
| new | 76 | 100 | 76% (67-83%) | -1.0 pts (-12.7 to +10.7) | -0.17 | 0.87 | 205 ms / 493 ms | none | SearchBot-v1 143 |
<!-- results:end -->
