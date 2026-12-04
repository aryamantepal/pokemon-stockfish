# Opponent-set sampler follow-ups: Arceus on main against Arceus on the branch (2026-12-04, $0)

Part of #140. Branch `set-sampler-followups` (`aa954f0`) does two of #151's follow-ups: with a known Tera type, each role that fits is weighted by 1/(its Tera types), and the sampled ability and Tera type are written into the opponent view, so one decision's simulations play one set.

Both arms played Arceus (`v2-pokechamp`) against Mewtwo (`v1-search`) at the same time, with the same seed, so they shared the machine's load:

```bash
python -m arena.run --challenger v2-pokechamp --benchmark v1-search --engine local --workers 1 \
  --timeout 10 --matches 300 --seed 3 --results-jsonl results/set-sampler-ab-2026-12-04/arm-<A|B>.jsonl
```

Arm A ran from main (`cfa3110`), arm B from the branch. Apple M5, 24 GB. Load average 4.2 at the start and 5.6 at the end (`load-*.txt`).

| | A (main) | B (branch) |
|---|---|---|
| Arceus wins | 153/300, 51.0% (45.4–56.6%) | 164/300, 54.7% (49.0–60.2%) |
| Timeouts, exceptions, unplayed | 0, 0, 0 | 0, 0, 0 |
| Mewtwo / Arceus fast-sim fallbacks | 0 / 0 | 0 / 0 |
| Arceus mean decision | 420 ms | 418 ms |
| Mean turns | 27.9 | 27.2 |
| Failed repeats (mostly a failed Protect) | 15 | 31 |

B − A = +3.7 points, pooled two-proportion z = 0.90, p = 0.37. Wilson 95% intervals.

## What it says

- No measured change in win rate. The direction is positive, but 300 battles per arm can't separate a 4-point difference from noise. About 2,000 per arm would be needed for that.
- No measured change in decision time.
- Failed repeats went from 15 to 31, almost all of them Protect (31 of 46 in arm B, two-sided binomial p = 0.026). It is not a regression:
  - The counter counts every Arceus Protect that failed, including those that failed because Arceus moved last, not only a second Protect in a row.
  - Earlier Arceus-against-Mewtwo runs failed Protect 0.0029 to 0.0056 times per move (19/6652, 15/4656, 18/4420, 26/7007, 39/6953). Arm B's 30/6043 (0.0050) is inside that range. Arm A's 15/6135 (0.0024) is the low outlier.
  - Decision probes (`decision-probes/`) gave main and the branch the same positions and engine seeds. Arceus picked a second Protect on the same 23 of 273 positions in both.
  - The branch keeps the Protect streak in the opponent view. `42bbd3a` adds a test for it.
- The branch is still a correctness fix: it matches how Showdown generates sets, and its tests check the weighting against the expected rates.
