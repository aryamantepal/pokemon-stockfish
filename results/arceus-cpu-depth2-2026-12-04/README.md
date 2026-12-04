# ArceusCPU with a faster depth 2, against Mewtwo under the 500 ms clock (2026-12-04, $0)

Part of #145. ArceusCPU (`v2-pokechamp-cpu`, `agents/arceus_cpu`) runs Arceus's depth-2 search as an anytime search inside a 400 ms budget. In `results/arceus-cpu-2026-12-04/`, depth 2 finished on 67% of decisions against Mewtwo. The target is at least 90%. This branch makes the search faster. It doesn't change what the search decides.

## Prediction (written before the 300-battle run)

- Depth 2 finishes on 92% to 96% of decisions (pilot: 93.2% at load 5.0 to 6.7).
- 0 timeouts and 0 forfeits.
- Win rate about 51%, likely 47% to 55%. 300 battles can't tell that from 50%.

## Result

300 battles against Mewtwo on the local runner, the same command and seed as `results/arceus-cpu-2026-12-04/`. That earlier run was main at `cfa3110`, before the hard deadline (#166) and before this branch.

| | earlier run (`cfa3110`) | this branch (`9b83a61`) |
|---|---|---|
| Depth 2 finished | 67% | **90.9%** (8,345 of 9,178 decisions) |
| Agent time median / p90 / p99 / max | 351 / 418 / 444 / 748 ms | 252 / 400 / 414 / 458 ms |
| Slowest decision by the harness clock | 532 ms | 459.6 ms |
| Timeouts (random move played) | 36, in 21 battles | **0** |
| Forfeits | 4 | **0** |
| Mewtwo fast-sim fallbacks | 22 | 0 |
| Agent exceptions, unplayed battles | 0, 0 | 0, 0 |
| ArceusCPU wins | 140 (46.7%), Wilson 95% 41.1% to 52.3% | **160 (53.3%), Wilson 95% 47.7% to 58.9%** |
| Against 50% | z = −1.15, p = 0.25 | z = +1.15, p = 0.25 |

Of the 833 decisions that didn't finish depth 2, 832 played the depth-1 answer and 1 played a partial depth 1. No decision fell back to HeuristicBot.

## Where the time went (before the change)

A profiled run on main at `fed2578`: 20 battles against Mewtwo with the same settings and seed 2, 602 decisions, load 2.3 at the start and 4.8 at the end. `prof_agent.py` wraps ArceusCPU and the harness with timers. `profile.jsonl` has one line per decision, and `profile.txt` is its summary (`summarize.py`). All times are means per decision.

| | ms | share of the decision |
|---|---|---|
| Whole decision (`Seat.decide`) | 312.8 | |
| Outside the search: state conversion 0.2, deepcopy 0.2, starting the search thread 1.5, harness 0.5 | about 2.5 | 1% |
| `step_many` (simulator calls), 22 calls and 851 pairs | 286.7 | 92% |
| of which waiting for the Node workers | about 230 | 74% |
| of which parsing their JSON replies | 16.0 | 5% |
| of which building result states (mostly `clone_state`, 27.6) | 37.7 | 12% |
| Evaluation | 18.2 | 6% |

- Little time is spent outside the search. The harness clock ran at most 7 ms longer than the agent's own (median 0.4 ms). With the hard deadline (#166), the agent answered at most 29 ms after its 400 ms budget, and the slowest decision by the harness clock took 429 ms. Time outside the search no longer comes near the 500 ms clock, so there was little to cut there.
- The search thread used only 71 ms of CPU. The rest of the time it waited for Node.
- Mewtwo runs on another thread of the same Python process, and its search overlapped ours for 194 ms per decision. Each Node reply has to win the GIL back from Mewtwo. Replaying the same positions offline, a busy Python thread added about 36 ms to a full depth-2 decision, all of it while waiting for Node. Depth 1 took 122 ms live against 86 ms offline.
- Inside Node, one pair (one sampled set of both teams playing one turn) takes 0.43 ms. 57% of that is the turn, 32% is `setPlayer` and the battle start, 3% is `new Battle`, 3% is set sampling, and about 1% is JSON. Showdown's event dispatch is about half of Node's own time.

So the costs to cut were the round trips to Node, which pay the GIL each time, and the battle Node builds for each pair.

## What changed (`9b83a61`)

1. **One request per turn of rounds** (`ShowdownSimEngine.step_rounds`, `search._rounds`). Depth 1's 8 sample rounds go to the workers in one request. Then the rounds of every second-turn search go in one more. Before, each round was a separate `step_many` call, about 22 per decision. Node streams back one reply line per round, and the search reads them as they come, so it still checks the budget between rounds. The request carries the time left, and Node skips the rounds it can't start in time. A skipped round ends the search as a spent budget does. The seeds are drawn in the same order as before, so every result is the same.
2. **Copy one built battle per request** (`showdown_sim.js`). Node builds the battle once for each request and leads, then deep-copies it for each pair instead of building it again. A copy takes 0.058 ms and a build 0.116 ms. The first pair in each Node process is played on both a copy and a fresh build. If the two differ, copying turns off and a warning goes to stderr. `SHOWDOWN_SIM_COPY=0` turns copying off.

Not done: fewer depth-1 samples when the ranking is already clear. That would change decisions, and the two changes above were enough. The worker count stays at 2, for the CPU League's 2 vCPU.

## Same decisions

- 13,980 simulator requests recorded from full depth-2 searches give byte-identical replies from the old code, the new code without copying and the new code with copying.
- Full depth-2 decisions on 80 recorded positions chose the same action with the old and the new code, 80 of 80.
- Tests: `test_step_rounds_gives_one_step_many_call_per_round` checks that `step_rounds` gives the same results and leaves the random state where `step_many` per round would. `test_pairs_played_on_copies_of_one_built_battle_match_a_build_each` checks copying against a build each. `test_sending_each_turns_rounds_at_once_changes_no_value` checks that Arceus's action values match one `step_many` call per round. `test_a_round_the_simulator_skipped_ends_the_search_as_a_spent_budget_does` covers the skipped rounds.

## Offline timing (no budget, full depth 2, 80 recorded positions)

`replay_busy.py`, alternating the old checkout (`fed2578`) and this branch, two rounds each. With `BUSY=1`, a Python thread spins the way Mewtwo does.

| | old | new |
|---|---|---|
| Mean decision | 261 to 265 ms | 204 to 206 ms |
| Mean with a busy thread | 297 to 303 ms | 215 to 217 ms |
| Finished within 400 ms | 88% to 89% | 98% to 100% |
| Within 400 ms with a busy thread | 79% to 84% | 98% to 100% |

Batching did most of it. With a busy thread, the old code lost about 36 ms per decision and the new code about 11 ms. Copying took 12 ms more off with a busy thread (229.8 to 217.9 ms mean, interleaved), and it cut Node's CPU time on 1,000 recorded requests from 18.2 s to 14.4 s.

## Run

Command, the same as `results/arceus-cpu-2026-12-04/` (branch `arceus-cpu-speed` at `9b83a61`, local runner, one battle at a time):

```bash
LANGFUSE_HOST= ARCEUS_DECISION_LOG=results/arceus-cpu-depth2-2026-12-04/ab-decisions.log \
  python -m arena.run --challenger v2-pokechamp-cpu --benchmark v1-search --engine local --workers 1 \
  --timeout 0.5 --matches 300 --seed 2 --results-jsonl results/arceus-cpu-depth2-2026-12-04/ab.jsonl
```

Machine: Apple M5 (10 cores), 24 GB, Node 26.5. Not quiet: load average 2.7 at the start (4.3 over 5 minutes) and 6.1 at the end, from a game and other sessions (`load-ab.txt`). The earlier run had 4.8 and 5.4. The run took 48 minutes.

A 20-battle pilot ran first (`pilot.*`, seed 2, load 5.0 at the start and 6.7 at the end). ArceusCPU won 11 of 20, with 0 timeouts and 0 Mewtwo fallbacks. Depth 2 finished on 93.2% of 615 decisions, with a median of 249 ms, p99 410 ms and max 423 ms. The slowest decision by the harness clock took 424.5 ms.

The depth-2 rate held steady through the run: 90.4%, 90.6% and 91.8% in its three thirds. 918 decisions took over 400 ms. 833 of them are the deadline answers (832 depth 1, 1 partial), median 407 ms. The other 85 are depth-2 answers between 400 and 417 ms, where depth 2 finished as the deadline came. 17 decisions took over 430 ms. The slowest took 458 ms, 58 ms past the budget, later than any answer in the profiled run (29 ms past at most) or in the 100-battle deadline run (448 ms by the harness clock).

## What it says

- Depth 2 now finishes on 90.9% of decisions, up from 67%. That meets #145's 90% target, but only just, and below the 92% to 96% I predicted. This machine was busy (load 4 to 6 for most of the run). A quieter machine should do better, and the CPU League's 2 vCPU host is untested.
- Timeouts and forfeits stay at 0, as predicted. The slowest answer took 459.6 ms by the harness clock, 40 ms inside the 500 ms clock. That margin is smaller than the 100 ms the 400 ms budget was meant to leave.
- ArceusCPU won 53.3% against Mewtwo (Wilson 95% 47.7% to 58.9%). I predicted about 51%. 300 battles can't tell this from 50% (p = 0.25). Against the earlier 46.7%, the difference is 6.7 points (two-proportion z = 1.63, p = 0.10), so it isn't significant either. The earlier run also lost 4 battles to forfeits, which #166 fixed. Arceus on a 10 s clock, with depth 2 on every decision, won 54% (712 of 1,310). This run is consistent with that, but it can't show it.
- Hosting ArceusCPU is a separate decision, and this branch doesn't host it.

## Files

- `ab.jsonl`, `ab-decisions.log`, `ab.out`, `load-ab.txt`: the 300-battle run. `python report.py ab.jsonl ab-decisions.log` prints the numbers above.
- `pilot.jsonl`, `pilot-decisions.log`, `pilot.out`, `load-pilot.txt`: the pilot.
- `prof_agent.py`, `profile.jsonl`, `profile.txt`, `summarize.py`: the profile of the old code. The profiled run was `PROF_LOG=profile.jsonl PROF_STATES=states.pkl python -m arena.run --challenger prof_agent.py` with the rest of the command above and `--matches 20`.
- `replay.py`, `replay_busy.py`: the offline timing, on the positions `prof_agent.py` pickles.
