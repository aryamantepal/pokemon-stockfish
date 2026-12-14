# Opponent-set sampler audit (#198, set prediction step 1)

How well `ShowdownSimEngine.sample_sets` (`consistentSet` / `completeSet` in `pkmn_engine/showdown_sim.js`) guesses an
opponent's hidden set, against the true sets in `data/rank-selfplay` (Arceus v Arceus, both sides logged).

```
python -m agents.setpred.audit --decisions data/rank-selfplay --out results/setpred-audit --every 1 --samples 8 --workers 8
```

Machine: Apple Silicon Mac, 10 cores, 8 worker processes. Runtime 31 s (smoke run, 5 battles: 4 s). Tests: `tests/test_setpred_audit.py`.

## Method

- Battles: the 269 held-out battles (`rank_data.is_heldout`) of the 2,750 in the logs. Every decision of both sides
  (`--every 1`). A row is one decision and one opponent Pokemon in that view's `opponent_revealed_team`: 76,902 rows.
- Truth: that Pokemon in the other side's first row of the same battle (item and ability as they were at the start).
- `current`: 8 draws of `sample_sets` per row, seeded from the run, battle, turn and side. Draws of a row are averaged.
- `headroom`: the same draw, restricted to the roles of the species whose move pool, abilities and Tera types hold the
  true set (uniform over the roles that fit). It knows the role, not the Tera type or the within-role picks.
- `prior`: the species' most common item, ability and Tera type over 400 unconditioned `randomSet` draws, and its most
  common moves that are not revealed. No use of what the view shows.
- Scored only on what the view does not show. Item, ability, Tera type: 1 if equal to the truth. Move recall: share of
  the true moves missing from the view that the draw has. Precision: share of the draw's moves that are true. Exact: every
  unknown part right (moves as a set).
- 95% intervals: percentile bootstrap over battles, 2,000 resamples, seed 198 (`select_lambda.boot_stat`). `n` is rows.
- Left out: speed evidence (`mon.speed_obs` is not in the decision log), so none of the samplers use it.

## Headline (all rows)

| metric | current | headroom (true role) | prior |
|---|---|---|---|
| item | 0.773 [0.759, 0.788] n=42,658 | 0.862 [0.850, 0.875] n=42,548 | 0.692 [0.669, 0.716] n=42,658 |
| ability | 0.953 [0.946, 0.959] n=48,994 | 0.972 [0.966, 0.978] n=48,954 | 0.913 [0.898, 0.926] n=48,994 |
| Tera type | 0.583 [0.572, 0.596] n=60,257 | 0.638 [0.625, 0.651] n=60,138 | 0.562 [0.541, 0.582] n=60,257 |
| unrevealed-move recall | 0.796 [0.789, 0.803] n=73,046 | 0.862 [0.855, 0.868] n=72,879 | 0.725 [0.711, 0.738] n=73,046 |
| unrevealed-move precision | 0.797 [0.790, 0.804] n=73,004 | 0.862 [0.856, 0.868] n=72,837 | 0.725 [0.711, 0.738] n=73,011 |
| exact (whole hidden part) | 0.433 [0.421, 0.444] n=76,609 | 0.501 [0.488, 0.514] n=76,442 | 0.300 [0.283, 0.317] n=76,609 |

Paired differences (same rows, 95% interval):

| metric | current minus headroom | current minus prior |
|---|---|---|
| item | -0.088 [-0.096, -0.079] | +0.082 [+0.064, +0.101] |
| ability | -0.019 [-0.024, -0.015] | +0.040 [+0.028, +0.052] |
| Tera type | -0.054 [-0.060, -0.048] | +0.021 [+0.004, +0.038] |
| recall | -0.065 [-0.069, -0.061] | +0.072 [+0.061, +0.083] |
| exact | -0.067 [-0.072, -0.062] | +0.133 [+0.118, +0.147] |

Headroom has no row where no role fits the true set: 167 rows (gardevoir 87, greninja 67, ogerponcornerstonetera 13),
left out of its numbers. Recall and precision are equal almost everywhere because the draw fills the set to four moves.

## By revealed moves (current / headroom / prior)

| revealed | rows | item | ability | Tera type | move recall | exact |
|---|---|---|---|---|---|---|
| 0 | 9,507 | 0.701 / 0.861 / 0.700 | 0.915 / 0.967 / 0.911 | 0.534 / 0.641 / 0.546 | 0.763 / 0.884 / 0.776 | 0.248 / 0.387 / 0.191 |
| 1 | 31,585 | 0.728 / 0.826 / 0.644 | 0.946 / 0.970 / 0.917 | 0.576 / 0.635 / 0.546 | 0.796 / 0.867 / 0.737 | 0.368 / 0.450 / 0.218 |
| 2 | 21,424 | 0.852 / 0.895 / 0.726 | 0.963 / 0.974 / 0.902 | 0.588 / 0.632 / 0.590 | 0.796 / 0.845 / 0.698 | 0.464 / 0.515 / 0.326 |
| 3 | 10,583 | 0.928 / 0.950 / 0.807 | 0.976 / 0.977 / 0.919 | 0.641 / 0.652 / 0.588 | 0.829 / 0.861 / 0.697 | 0.633 / 0.654 / 0.481 |
| 4 | 3,780 | 0.956 / 0.953 / 0.838 | 0.993 / 0.993 / 0.920 | 0.641 / 0.643 / 0.528 | n/a (see below) | 0.721 / 0.721 / 0.625 |

Intervals for every cell, the turn breakdown (1-3, 4-7, 8-12, 13+) and the difference tables are in `summary.json`.
At four revealed moves recall is defined on 35 rows only (revealed moves the true set lacks, below); it is 0 there.

## Counts

- Pokemon matched to the other side's team: 76,730 by species id, 172 by base species (palafinhero, terapagosterastal,
  ogerpontealtera, eiscuenoice, mimikyubusted, morpekohangry, ogerponcornerstonetera), 0 unmatched, 0 ambiguous. 1 row
  had no rows from the other side and is left out (76,903 views, 76,902 scored).
- The view shows an item that differs from the start item on 44 rows, an ability that differs on 302 rows (Terapagos
  shows terashell, started terashift, and similar), a Tera type that differs on 35 rows, and a revealed move the true set
  lacks on 192 revealed moves. These rows are kept; only the unknown parts are scored.
- The view's item is None (lost or used) on 9,467 rows; the sampler treats it as "no item" and the item metric skips it.
- Sampler counters over the 612,872 draws of `current` (`sampler_stats["sample"]`): matched 564,640, free 44,904,
  composed 616 (no draw held every revealed move), relaxed1 208 (revealed item dropped), relaxed2 2,120 (item and ability
  dropped), relaxed3 384 (also Tera type), noData 0; 1,640 revealed moves no role of their species has.
  The relaxed and composed draws are 0.5% of the total.
