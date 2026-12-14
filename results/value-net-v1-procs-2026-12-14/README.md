# Value net v1 generator through the agent-process runner: 3-battle smoke (#198)

Checks that `rank_selfplay` logs Arceus's root search when each agent decides in a process of its own (#206). Before this change the child kept `last_search` and the runner read nothing, so every line came out without `search` (the new `agent_process` case of `test_the_local_runner_logs_the_search_and_both_seats_fallbacks` failed with `KeyError: 'search'`).

Command, on a 4-vCPU Linux cloud machine (Python 3.13, Showdown at the pinned commit), nothing else running:

```
python -m agents.tinypolicy.rank_selfplay --battles 3 --workers 1 --seed 198400 --out /tmp/rank-smoke
```

| | |
|---|---|
| Battles | 3 played, 0 dropped, all tagged `clean` |
| Fallbacks, timeouts, forfeits, agent exceptions | 0 on both seats |
| Decisions logged | 222 |
| With a `search` (all on Showdown's simulator) | 217 |
| Rankable decisions | 217 |
| Wall time | 87.1 s, 124.0 battles an hour on 1 worker |

This is a check that the logging works, not a rate to plan on: three battles on a different machine from the Mac runs. The shards stay out of git; the summary, per-battle tags and results are here.
