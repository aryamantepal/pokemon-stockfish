# mewtwo-vs-sweeper

## Prediction (written before any battle was played)

Diagnosis: SearchBot's BOOST_VALUE prices a +2 attacker at 0.15 of a Pokemon, so lookahead cannot see a sweep (measured: diagnose.py, total eval moves 0.15). Prediction: with SWEEP_VALUE=0.4 Mewtwo beats SetupSweeper 4 to 8 points more often than the unchanged Mewtwo; the 300-battle confirmation interval for the difference will be about plus or minus 7 points, so it may not exclude 0. Against Alakazam (held out) no change within noise.

## Setup

- **Command:** `python -m arena.ab --name mewtwo-vs-sweeper --out-dir results/setup-sweeper-eval-2026-11-27/mewtwo-vs-sweeper --predict 'Diagnosis: SearchBot'"'"'s BOOST_VALUE prices a +2 attacker at 0.15 of a Pokemon, so lookahead cannot see a sweep (measured: diagnose.py, total eval moves 0.15). Prediction: with SWEEP_VALUE=0.4 Mewtwo beats SetupSweeper 4 to 8 points more often than the unchanged Mewtwo; the 300-battle confirmation interval for the difference will be about plus or minus 7 points, so it may not exclude 0. Against Alakazam (held out) no change within noise.' --agent v1-search --control old=results/setup-sweeper-eval-2026-11-27/mewtwo_old.py --challenger new=v1-search --opponent agents/setup_sweeper/agent.py --screen-battles 100 --confirm-battles 300 --workers 2 --timeout 0.5 --heldout v0-heuristic --heldout-battles 100`
- **Commit:** `865f18ee2444085beedd32bef90134389dd1fcc2 (uncommitted changes)`
- **Machine:** macOS-26.5.2-arm64-arm-64bit-Mach-O, Apple M5, 10 cores, 24 GB, load average at start 7.7 / 7.6 / 5.1
- **Started:** 2026-11-27 14:18:19 EST
- **Control:** old: agent results/setup-sweeper-eval-2026-11-27/mewtwo_old.py, (no env)
- **Challenger:** new: agent v1-search, (no env)
- **Opponent:** agents/setup_sweeper/agent.py
- **Engine:** local
- **Format:** gen9randombattle
- **Clock:** 0.5 s a decision
- **Battles:** 100 each in tier 1, 300 each in tier 2, 100 each against v0-heuristic
- **Drop rule:** tier 1 drops a challenger only if the upper 95% bound of (challenger - control) is below 0 points
- **Parallelism:** 2 workers per config

## Results

<!-- results:start -->
### Tier 1: screen, 100 battles each against agents/setup_sweeper/agent.py

| config | wins | n | Wilson 95% | vs control | z | p | mean / max decision | flags | fast-sim fallbacks |
|---|---|---|---|---|---|---|---|---|---|
| old | 73 | 100 | 73% (64-81%) | (control) | (control) | (control) | 151 ms / 527 ms | none | MewtwoOld 899 |
| new | 79 | 100 | 79% (70-86%) | +6.0 pts (-5.8 to +17.6) | 0.99 | 0.32 | 175 ms / 480 ms | none | SearchBot-v1 406 |

- **new:** advances

(running)
<!-- results:end -->
