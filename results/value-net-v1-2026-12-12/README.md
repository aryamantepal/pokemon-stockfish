# Value net v1: generator dry run (#198)

Code only: no model was trained beyond a 30-step smoke. This is the one 10-battle dry run of
`agents/tinypolicy/rank_selfplay.py`, to check the logs and size a later run.

## Command

```
python -m agents.tinypolicy.rank_selfplay --battles 10 --workers 1 --seed 198400 --out <scratch>/rank-dryrun
```

Played on this branch at 93749e2 (value-net-198 with origin/main merged in, so it has the Mewtwo timing fix and
per-seat fallback counts from #196), Arceus v Arceus (`agents/arceus_traced` on both seats), 10 s clock, at `nice 5`.
Started 2026-12-12 08:04:15 UTC. The decision shards (302 KB) stay out of git, as `/data/` does; the per-battle records,
battle tags and summary are here.

## Numbers

| | |
|---|---|
| Battles | 10 of 10 played, 0 dropped; challenger won 5, no draws; 34.7 turns on average |
| Wall time | 208.3 s on 1 worker: **172.9 battles an hour** |
| Decisions logged (both sides) | 784; 767 with a search, all on Showdown's simulator; the other 17 had one legal action and no search |
| Fallbacks | none: 10 battles clean, 0 fast-sim decisions on either seat |
| Timeouts, forfeits, exceptions | 0 on either seat |
| Arceus's decision time (search's own clock) | mean 463 ms, median 457 ms, max 1,164 ms; every search finished its depth-2 turn |
| Load average (1 min, every 15 s) | mean 11.7, 8.3 to 13.5, on 10 cores; session-1's Arceus v Mewtwo run was going, and Civ VI and macOS's Bluetooth daemon each held about a core (checked just after) |

What the logs hold, from `rank_data.py` (`dataset-audit.json`):

- 732 of the 767 searched decisions are kept; 35 are dropped because every sibling had the same root value.
- 7.6 siblings per kept decision on average. Arceus played the sibling with the best root (one-turn) value in 68.6%
  of them; in the rest the depth-2 turn changed its pick.
- Siblings are close in value: the median spread between a decision's best and worst root value is 1.36 units (of
  `SearchBot.evaluate_state`), and the median gap between the best two is 0.18. The ranking losses' defaults
  (`temperature` 0.5, `margin` 0.1, `clip` 10) come from these spreads, not from tuning.

The two 30-step smokes (`smoke-listwise.json`, `smoke-pairwise.json`) only show the training entrypoint runs end to
end; their held-out set is one battle (63 decisions), too small to read anything into.

## Size of a full run

At the measured 172.9 battles an hour on 1 worker, with about 77 searched decisions and 30 KB of shards per battle:

| workers | hours | battles | searched decisions | shards |
|---|---|---|---|---|
| 1 | 1 | 172 | 13,192 | 5 MB |
| 1 | 4 | 691 | 53,000 | 21 MB |
| 1 | 8 | 1,382 | 105,999 | 42 MB |
| 4* | 8 | 5,531 | 424,228 | 167 MB |

\* Extrapolated: assumes each worker keeps the 1-worker rate. Each worker runs 5 Node processes (the battle host and
two simulator workers per Arceus), so 4 workers want about 20 Node processes on 10 cores, and the rate per worker
will drop. Measure it with a short 4-worker run on an idle Mac before sizing a long one.
