# Fallback audit, 2026-12-10

Three 500-battle Random Battle baselines against Mewtwo (`v1-search`), with the per-seat fallback fields from this branch. All three ran on one 10-core Mac, side by side, one worker each, `--seed 173000`, `--engine local`. Arceus had its 10 s clock and the other two had the 500 ms clock. Run with `run_all.sh`, finished with `run_part2.sh`, and analysed with `python results/fallback-audit-2026-12-10/analyse.py`.

## Results

"No fallback" keeps only the battles in which neither seat decided anything on the fast sim.

| run | battles | wins/n | rate | Wilson 95% |
|---|---|---|---|---|
| Arceus v Mewtwo | all | 253/499 | 50.7% | 46.3% to 55.1% |
| | no fallback | 228/460 | 49.6% | 45.0% to 54.1% |
| ArceusCPU v Mewtwo | all | 273/499 | 54.7% | 50.3% to 59.0% |
| | no fallback | 249/464 | 53.7% | 49.1% to 58.2% |
| TinyPolicy (best BC) v Mewtwo | all | 210/500 | 42.0% | 37.8% to 46.4% |
| | no fallback | 77/256 | 30.1% | 24.8% to 36.0% |

Fast-sim fallbacks by seat (decisions, the battles they fell in, and why):

| run | challenger | Mewtwo (benchmark) |
|---|---|---|
| Arceus v Mewtwo | 0 | 671 in 39 battles: `too_slow` 661, `no_known_opponent` 10 |
| ArceusCPU v Mewtwo | 0 | 441 in 35 battles: `too_slow` 426, `no_known_opponent` 15 |
| TinyPolicy v Mewtwo | 0 (no lookahead) | 5,317 in 244 battles: `too_slow` 5,259, `no_known_opponent` 58 |

TinyPolicy's "all" rate counts nearly half its battles against a Mewtwo that was playing on the fast sim. Its no-fallback rate, 30%, is the one to quote.

## The `too_slow` fix, and TinyPolicy again

`SearchBot` (`agents/v1_search/agent.py`) now recovers from one slow round:

- No timing sample counts for more than `PAIR_SAMPLE_CAP_S` (0.3 s a pair, the round cap), so a pause timed as a round can no longer set a 640,000 ms estimate.
- A faster round lowers the estimate by an EWMA with weight 0.3. A slower round still becomes the estimate at once, so an engine that really is slow does not start a 500 ms round against the clock.
- After `RETIME_EVERY` (5) decisions in a row skipped as too slow, the bot times 4 pairs again and uses that as the estimate. If the round now fits, it searches on that same decision. One stall therefore costs at most 4 fallback decisions.

`tests/test_search_bot.py::test_one_stalled_round_does_not_shut_off_the_lookahead` injects a 640 s sample and checks that the estimate returns to normal after 4 fallbacks. `test_a_slow_engine_is_still_skipped_after_re_timing` checks that an engine that really is slow keeps falling back without running a full slow round.

TinyPolicy (best BC) v Mewtwo was played again on the same 500 battles (`--seed 173000 --first-battle 1`), alone on the machine (load average about 3 to 4), into `tinypolicy-vs-mewtwo-retimed.jsonl`:

| run | battles | wins/n | rate | Wilson 95% |
|---|---|---|---|---|
| TinyPolicy v Mewtwo, after the fix | all | 151/500 | 30.2% | 26.3% to 34.4% |
| | no fallback | 131/448 | 29.2% | 25.2% to 33.6% |

| seat | fallbacks |
|---|---|
| TinyPolicy (challenger) | 0 (no lookahead) |
| Mewtwo (benchmark) | 61 in 52 battles: `no_known_opponent` 57, `too_slow` 4 |

The 4 `too_slow` decisions are all in battle 2, from one re-time cycle (45 pairs at 21.35 ms each), and none came after. The "all" rate fell from 42.0% to 30.2%, and it now agrees with the first run's no-fallback rate (30.1%). The 42% came from a Mewtwo that was playing on the fast sim.

### Arceus and ArceusCPU again

Both runs were played again with the fix, one at a time, on the same 500 battles (`--seed 173000 --first-battle 1`), each under `caffeinate`, with `run_retimed.sh arceuscpu` and then `run_retimed.sh arceus`. They ran from a worktree at 9789d5b. Each run logged its load average once a minute to `*-retimed.load.log`. Another session did light data work on the machine during both runs. No battle went unplayed and no decision missed its clock.

| run | battles | wins/n | rate | Wilson 95% |
|---|---|---|---|---|
| ArceusCPU v Mewtwo, after the fix | all | 253/500 | 50.6% | 46.2% to 55.0% |
| | no fallback | 241/480 | 50.2% | 45.8% to 54.7% |
| Arceus v Mewtwo, after the fix | all | 254/500 | 50.8% | 46.4% to 55.2% |
| | no fallback | 248/489 | 50.7% | 46.3% to 55.1% |

| run | challenger | Mewtwo (benchmark) | load average (1 min) |
|---|---|---|---|
| ArceusCPU v Mewtwo | 0 | 24 in 20 battles: `no_known_opponent` 19, `too_slow` 5 (battles 56 and 335) | mean 5.7, 4.2 to 12.6 |
| Arceus v Mewtwo | 0 | 12 in 11 battles: `no_known_opponent` 9, `too_slow` 3 (battles 101, 263 and 276) | mean 9.0, 2.8 to 54.6 (above 15 for 10 of 86 minutes, 01:01 to 01:20) |

Before the fix, Mewtwo had 426 `too_slow` fallbacks in the ArceusCPU run and 661 in the Arceus run. After it, there were 5 and 3, each from a short slow spell that the re-timing cleared. Even the load spike to 54.6 in the Arceus run cost only a few decisions.

Neither bot beats Mewtwo: both intervals include 50%. ArceusCPU's earlier 54.7% (273/499) came partly from Mewtwo's fallbacks. Arceus took 258 ms a decision on average (2.0 s at most), within its 10 s clock.

## The pause, and how the runs were finished

The runs were paused with SIGSTOP at about 01:58 for about 13 hours because the machine was under heavy load. TinyPolicy had already finished all 500 battles. Arceus had written 359 battles, and ArceusCPU 418.

The pause broke both live runs when they resumed:

- Mewtwo's per-pair timing estimate in each run recorded the pause as one lookahead round (647,033 ms a pair in the Arceus run and 627,123 ms in the ArceusCPU run). From then on it fell back to the fast sim (`too_slow`) on every decision.
- In the Arceus run, the Arceus call that spanned the pause made Arceus forfeit every later battle ("still running a call from a previous battle"). That gave 39 unplayed battles of 1 turn.

Both runs were stopped. The battle each one was playing at the pause (Arceus 360, ArceusCPU 419) was dropped. Every row written after the pause is kept in `*-postpause-discarded.jsonl`, and the analysis leaves those rows out. The missing battles (Arceus 361 to 500 and ArceusCPU 420 to 500) were played in fresh processes with `--first-battle`, a new `arena.run` option. A battle's number fixes its sides and, with the same `--seed`, its seeds, so these are the same battles a run from 1 would have played (`tests/test_local.py::test_a_run_from_a_later_battle_replays_the_same_battles`). The Mewtwo and Arceus instances are fresh, so any state they carry between battles starts over. Each run has 499 battles.

## Audit steps

**Mewtwo's fast-sim fallbacks: root cause.** Only two triggers fired. `engine_dead`, `engine_failed` and `no_showdown` never fired in any run.

- `too_slow`, 6,346 decisions in total, from a ratchet in `SearchBot._choose` (`agents/v1_search/agent.py`). A round slower than the running estimate becomes the new estimate at once. A round projected over `ROUND_CAP_S` (0.3 s) is never started, and the first round raises `_OutOfTime`. Nothing is timed when no round runs, so the estimate never comes back down. It resets only when the lookahead process is recycled, every 150 battles. One slow round under load therefore disables Mewtwo's lookahead for up to 150 battles. In TinyPolicy's run, a single estimate of 481.75 ms a pair accounts for 3,725 fallback decisions. The `too_slow` fallbacks came in runs of battles: TinyPolicy battles 4 to 300, when three runs shared the machine and the load average reached 10 to 17 (`load.log`); Arceus battles 6 to 284; ArceusCPU battles 9 to 60. Part 2 had fewer (309 for Arceus and 52 for ArceusCPU, in battles 432 to 448 and 442 to 499). Fixed on this branch: see the next section.
- `no_known_opponent`, 83 decisions: every opponent Pokémon Mewtwo knows of has fainted and the next one is unrevealed, so Showdown's simulator has no opponent to play. This is expected and rare (0.02 to 0.12 per battle).

**Mirror-match per-seat attribution.** Fixed in dbc88a9. Each seat's fallbacks are read from its own agent instance (`TimedAgentWrapper.take_fallbacks`) rather than by agent name, so two seats with the same name are counted separately (`tests/test_fallbacks.py::test_two_seats_with_the_same_name_are_counted_separately`).

**Mandatory fallback logging and `--no-fallback`.** Done in dbc88a9. Every per-battle record must carry `challenger_fallbacks`, `benchmark_fallbacks` and both `*_fallback_reasons`. `ResultsWriter` and `arena.ab` refuse a record without them, or one whose total disagrees with its reasons. `--no-fallback` makes the first fallback raise `LookaheadFallbackError`, which names the seat and battle and stops the run. All 68 tests in `test_fallbacks.py`, `test_local.py` and `test_ab.py` pass.

**Golden test for `test_perf_equivalence`.** Checked again today. The pre-#191 commit (7e08be0) passes 10 of 10. #191 (3390e66) fails `test_seeded_local_showdown_battles_replay_identically`, because reading our own Tera type changes the seeded Showdown battle and #191 did not record the golden again. This branch records the golden again and passes 10 of 10.
