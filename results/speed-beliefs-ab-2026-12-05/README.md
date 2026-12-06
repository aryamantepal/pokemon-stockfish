# Move order as evidence about the opponent's set: Arceus on main against Arceus on the branch (2026-12-05, $0)

Part of #140. Branch `speed-order-beliefs-140` (`f9b2a09`) weights the opponent's sampled random-battle sets by who moved first in earlier turns. Main is `fed2578`.

## What the branch does

- `pkmn_engine/speed_evidence.py`: `SpeedTracker` snapshots our active's effective speed and the opponent active's visible speed multiplier (boosts, paralysis, Tailwind) at each decision. At the next decision it reads the previous turn's move events (`BattleState.last_turn_moves`, from poke-env's message log) and records who moved first.
- A turn counts only when each side used exactly one move, both are priority-0 attacks (status moves are out because of Prankster), the movers are the Pokémon snapshotted, and Trick Room was down.
- `showdown_sim.js`: when a Pokémon has observations, the sampler first draws only sets whose speed explains every order. Speed is its stat (exact in random battles: 84 EVs, 31 IVs, neutral nature) times the visible multiplier, times 1.5 for Choice Scarf (0.5 for Iron Ball), times 2 for Swift Swim, Chlorophyll, Sand Rush, Slush Rush or Surge Surfer in the matching weather or terrain. Equal speeds fit either order. If no set fits, the observations are dropped and the draw is as before (`speedSeen` and `speedFiltered` in `sampler_stats()` count both cases).
- Only `Arceus` and its subclasses can use it (`SPEED_BELIEFS` in `agents/arceus/agent.py`). It ships off, since it made no measured difference. Mewtwo is unchanged.

Dropped: damage dealt and taken. Inferring attack stats, Choice Band or Specs, Life Orb or Assault Vest from a damage number needs the roll, crit, screens and weather to be modelled exactly, and one miss rules out the true set. Move order needs none of that. It mostly separates a Choice Scarf from the rest, and that is all this tests.

## Setup

Both arms played Arceus (`v2-pokechamp`) against Mewtwo (`v1-search`) at the same time, with the same seed, so they shared the machine's load:

```bash
LANGFUSE_HOST= python -m arena.run --challenger v2-pokechamp --benchmark v1-search --engine local --workers 1 \
  --timeout 10 --matches 300 --seed 3 --results-jsonl results/speed-beliefs-ab-2026-12-05/arm-<A|B>.jsonl
```

Arm A ran from main (`fed2578`, a detached checkout), arm B from the branch. Apple M5, 24 GB. Other agents were running battles on the machine: the load average was 32.4 at the start (`load-start.txt`), 16 to 20 at the checks during the run, and 1.8 after it ended. `load-end.txt` was written by a watcher whose clock was stale; its 2.5 reading is not the end-of-run load.

## Results

| | A (main) | B (branch) |
|---|---|---|
| Arceus wins | 156/300, 52.0% (46.4–57.6%) | 154/300, 51.3% (45.7–56.9%) |
| Timeouts, exceptions, unplayed, random moves | 0, 0, 0, 0 | 0, 0, 0, 0 |
| Arceus fast-sim fallbacks | 0 | 0 |
| Mewtwo fast-sim fallbacks (decisions, battles) | 106 in 6 | 63 in 5 |
| Arceus mean decision | 482 ms | 488 ms |
| Arceus slowest decision | 2.63 s | 2.15 s |
| Mean turns | 28.5 | 27.0 |

B − A = −0.7 points, pooled two-proportion z = −0.16, p = 0.87. Wilson 95% intervals.

## What it says

- No measured change in win rate. The difference is far inside the noise: 300 battles per arm can't see less than about 8 points, and a 2-point effect would need about 6,000 per arm.
- No measured change in decision time (482 against 488 ms, within the spread between runs under this load).
- The Mewtwo fallbacks are Mewtwo's own rule that a slow simulator round plays on the fast sim. They came from the machine's load, hit both arms, and are not Arceus fallbacks. #167's run saw none because the load was lower.
- The evidence does arrive: in a 6-battle probe the tracker recorded 40 usable turns (about 7 per battle). I did not measure how often an observation changed a sampled set in the 300 battles.

Why a larger effect is unlikely: speed order can only tell a Scarf set from the rest, and Mewtwo rarely opens on a Scarf. A test that could show an effect would need positions where the sampled item decides the search's best action.
