# Value net v1: move-ranking data, training and a paired battle test (#198)

**Verdict: ArceusRank is not stronger than Arceus.** Against Mewtwo on the same 500 seeds it won 52.4% and Arceus won
50.0%: +2.4 points, 95% interval -3.1 to +7.9, McNemar p = 0.43. The bar set before the run was at least +3 points
with p < 0.05. The next track is opponent-set prediction.

Played on a 10-core Mac (macOS 26.5, Python 3.14.7, Showdown at the pinned 3a766f2) from `value-net-v1-procs`
(4a6cf45, #210) plus this branch. No Modal, no paid calls. The decision shards (`data/`) and checkpoints (`checkpoints/`)
stay out of git; per-battle records, summaries, load logs and reports are here.

## 1. Timing (`timing/`)

```
python -m agents.tinypolicy.rank_selfplay --battles 20 --workers 4 --seed 198401 --out data/rank-timing
```

| | 1 worker (#208's dry run) | 4 workers |
|---|---|---|
| Battles an hour | 172.9 | **520.6** (130.1 a worker) |
| Fallbacks, challenger / benchmark | 0 / 0 | 0 / 0 |
| Timeouts, exceptions | 0 | 0 |
| Load average (1 min) | mean 11.7 | mean 20.0, max 29.8 |

No seat fell back, so self-play used 4 workers.

## 2. Self-play (`selfplay/`)

```
python -m agents.tinypolicy.rank_selfplay --battles 2760 --workers 4 --seed 198402 --out data/rank-selfplay
```

Twice the 1,380 asked for, since 4 workers stayed clean. Arceus v Arceus (`agents/arceus_traced` on both seats), 10 s
clock. Started 2026-12-14 01:46 UTC.

| | |
|---|---|
| Battles | 2,760 of 2,760, 0 dropped; all tagged `clean` |
| Fallbacks (fast-sim decisions) | challenger 0, benchmark 0 |
| Timeouts | challenger 21, benchmark 22, in battles 892 to 895 and 1741 to 1762 (`run.out`) |
| Exceptions | 0 on either seat |
| Decisions logged | 187,764; 183,156 with a search, all on Showdown's simulator |
| Rate | 528.1 battles an hour by the run's own clock (18,815 s) |
| Load average (1 min, every 15 s, `loadavg.log`) | mean 43.9, max 176.9 on 10 cores |

The run's clock does not count time the Mac spent asleep. The Mac slept for 71 minutes when its battery ran out
(03:39 to 04:50 UTC), and the timeouts in battles 892 to 895 came as it woke. Those in 1741 to 1762 came while another
session's jobs ran on the same Mac (load 50 to 60, later over 100). A timeout plays a random move and logs no search,
so `rank_data` drops those decisions (`no_search`).

## 3. Dataset and training

```
python -m agents.tinypolicy.rank_data --decisions data/rank-selfplay --dataset data/rank-v1/dataset.npz --out results/rank-v1
python -m agents.tinypolicy.rank_net --dataset data/rank-v1/dataset.npz --out checkpoints/rank-v1/listwise --loss listwise
python -m agents.tinypolicy.rank_net --dataset data/rank-v1/dataset.npz --out checkpoints/rank-v1/pairwise --loss pairwise
python -m agents.arceus_rank.select_lambda --dataset data/rank-v1/dataset.npz \
    --checkpoints checkpoints/rank-v1/listwise checkpoints/rank-v1/pairwise --out results/rank-v1
```

`audit.json`: 173,432 decisions kept from 2,747 battles (4,608 dropped with no search, 9,724 with every sibling equal);
7.6 siblings per decision; Arceus played the best root value in 70.1%. Split by battle: fit 138,940 decisions,
validation 17,324 (262 battles), held out 17,168 (268 battles). Default training options (`report-*.json`,
`train-*.log`), on the CPU in under 3 minutes each.

Held-out scores, with 95% percentile intervals from 2,000 resamples of the battles (`lambda.json`):

| loss | top-1 vs best root value | chance | sibling pairs in order | chance | played move | chance |
|---|---|---|---|---|---|---|
| listwise | 39.6% (38.6 to 40.5) | 15.0% | 72.7% (72.2 to 73.3) | 50% | 37.9% (37.0 to 38.8) | 15.0% |
| pairwise | 38.9% (37.9 to 39.8) | 15.0% | 74.2% (73.6 to 74.7) | 50% | 37.4% (36.6 to 38.4) | 15.0% |

Both are well above chance, so the plan went on.

## 4. ArceusRank and its lambda

`agents/arceus_rank/`: Arceus at its fixed setting, except that it chooses the 2 actions it searches a turn deeper by
`root value + lambda * (rank-net score - mean over the candidates)`. The values, the deeper search and the final pick
among the kept 2 are unchanged. The hook is `Roles.rank_bonus` in `agents/pokechamp/search.py`, used only at the root
and off unless set. `tests/test_arceus_rank.py` checks that it loads a checkpoint and plays plain Arceus's move at
lambda 0.

How lambda was picked: the logs hold a deeper value only for the 2 candidates Arceus kept. So the score for a lambda is
how often `root + lambda * score` orders those two the way the deeper search did, over decisions where their deeper
values differ (a tie counts half). At lambda 0 this is how often the root order already agrees. The checkpoint is the
one with the better validation pair accuracy (pairwise, 74.6% against 73.1%). Lambda is the grid value with the best
validation score:

| lambda | 0 | 0.01 | 0.02 | **0.05** | 0.1 | 0.2 | 0.5 | 1 | 5 |
|---|---|---|---|---|---|---|---|---|---|
| validation agreement | 67.87% | 68.33% | 68.36% | **68.37%** | 68.31% | 67.48% | 65.78% | 63.68% | 59.60% |
| top-2 changed | 0% | 11.1% | 12.1% | **14.3%** | 18.3% | 24.9% | 37.4% | 47.8% | 63.5% |

On the held-out battles, lambda 0.05 scored 69.05% (68.22 to 69.85) against 68.70% (67.86 to 69.51) at lambda 0, a gain
of +0.35 points (0.00 to +0.68), and changed the top 2 in 14.7% of decisions. That small offline gain matches the
result in battle.

## 5. Paired test (`paired/`)

`paired/run.sh`: ArceusRank (pairwise net, lambda 0.05), then plain Arceus (`v2-pokechamp`), each against Mewtwo
(`v1-search`), 500 battles, `--engine local --seed 198500 --timeout 10 --workers 2`, one arm after the other, each agent
in its own process. 08:27 to 09:10 UTC and 09:10 to 09:50 UTC. Load average (1 min) mean 8.1, max 10.0. Summary:
`summary.json` (`summarize.py`).

| | win rate | Wilson 95% | challenger fallbacks | Mewtwo fallbacks | timeouts | exceptions |
|---|---|---|---|---|---|---|
| ArceusRank | 262/500, 52.4% | 48.0% to 56.7% | 0 | 13 decisions in 12 battles (`no_known_opponent`) | 0 | 0 |
| Arceus | 250/500, 50.0% | 45.6% to 54.4% | 0 | 20 decisions in 20 battles (`no_known_opponent`) | 0 | 0 |

| paired, ArceusRank minus Arceus | n | gap | 95% interval | ArceusRank only won / Arceus only won | McNemar exact p |
|---|---|---|---|---|---|
| all seeds | 500 | +2.4 points | -3.1 to +7.9 | 103 / 91 | 0.43 |
| seeds with no fallback on either seat in either arm | 473 | +2.5 points | -3.1 to +8.2 | 99 / 87 | 0.42 |

ArceusRank took 258 ms a decision on average (974 ms at most), against 230 ms (705 ms) for Arceus.

## 6. Verdict

The bar set in advance: ArceusRank ahead by at least 3 points with p < 0.05. It is ahead by 2.4 points with p = 0.43,
so **it does not pass**. The rank net learned the search's order well above chance, but reordering which moves get the
deeper search did not make Arceus measurably stronger. Next track: opponent-set prediction.
