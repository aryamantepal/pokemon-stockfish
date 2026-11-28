# arceus-vs-sweeper

## Prediction (written before any battle was played)

new Arceus 3 to 8 points better than old against SetupSweeper; within 3 points of old against Mewtwo

## Setup

- **Command:** `python -m arena.ab --name arceus-vs-sweeper --out-dir results/setup-sweeper-eval-2026-11-27/arceus-vs-sweeper --predict 'new Arceus 3 to 8 points better than old against SetupSweeper; within 3 points of old against Mewtwo' --agent v2-pokechamp --control old=results/setup-sweeper-eval-2026-11-27/arceus_old.py --challenger new=v2-pokechamp --opponent agents/setup_sweeper/agent.py --screen-battles 100 --confirm-battles 200 --heldout v1-search --heldout-battles 100 --engine local --workers 2 --timeout 60`
- **Commit:** `a2fe888e6849d512cdb959e6686717acbf92ef71`
- **Machine:** macOS-26.5.2-arm64-arm-64bit-Mach-O, Apple M5, 10 cores, 24 GB, load average at start 6.8 / 5.5 / 5.8
- **Started:** 2026-11-27 19:30:03 EST
- **Control:** old: agent results/setup-sweeper-eval-2026-11-27/arceus_old.py, (no env)
- **Challenger:** new: agent v2-pokechamp, (no env)
- **Opponent:** agents/setup_sweeper/agent.py
- **Engine:** local
- **Format:** gen9randombattle
- **Clock:** 60 s a decision
- **Battles:** 100 each in tier 1, 200 each in tier 2, 100 each against v1-search
- **Drop rule:** tier 1 drops a challenger only if the upper 95% bound of (challenger - control) is below 0 points
- **Parallelism:** 2 workers per config

## Results

<!-- results:start -->
### Tier 1: screen, 100 battles each against agents/setup_sweeper/agent.py

| config | wins | n | Wilson 95% | vs control | z | p | mean / max decision | flags | fast-sim fallbacks |
|---|---|---|---|---|---|---|---|---|---|
| old | 77 | 100 | 77% (68-84%) | (control) | (control) | (control) | 681 ms / 4,708 ms | none | 0 |
| new | 81 | 100 | 81% (72-87%) | +4.0 pts (-7.3 to +15.2) | 0.69 | 0.49 | 698 ms / 4,089 ms | none | 0 |

- **new:** advances

### Tier 2: confirm, 200 fresh battles each against agents/setup_sweeper/agent.py

| config | wins | n | Wilson 95% | vs control | z | p | mean / max decision | flags | fast-sim fallbacks |
|---|---|---|---|---|---|---|---|---|---|
| old | 145 | 200 | 72% (66-78%) | (control) | (control) | (control) | 772 ms / 5,251 ms | none | 0 |
| new | 162 | 200 | 81% (75-86%) | +8.5 pts (+0.2 to +16.7) | 2.01 | 0.04 | 817 ms / 7,950 ms | none | 0 |

- **new:** better (+8.5 points, 95% interval +0.2 to +16.7).

### Held out: 100 battles each against v1-search

Not tuned on, and decides nothing.

| config | wins | n | Wilson 95% | vs control | z | p | mean / max decision | flags | fast-sim fallbacks |
|---|---|---|---|---|---|---|---|---|---|
| old | 55 | 100 | 55% (45-64%) | (control) | (control) | (control) | 790 ms / 2,400 ms | none | SearchBot-v1 1 |
| new | 49 | 100 | 49% (39-59%) | -6.0 pts (-19.4 to +7.7) | -0.85 | 0.40 | 796 ms / 2,627 ms | none | SearchBot-v1 10 |
<!-- results:end -->
