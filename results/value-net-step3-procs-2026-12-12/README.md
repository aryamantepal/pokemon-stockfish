# #198 step 3 rerun on #206's runner: ArceusValue vs Arceus against Mewtwo, 200 seeds each

This reruns step 3 (`results/value-net-v0-2026-12-11/step3/`) on draft #206's runner, where each agent decides in a process of its own. Step 3 ran both agents of a battle on two threads of one Python process. In step 3, Mewtwo fell back 46 times against Arceus with the value net and 12 times against plain Arceus. The question was whether those fallbacks came from the shared process and explain the value net's deficit.

## Setup

- Code: `agent-procs` at 99f8d0f (#206), merged with `origin/value-net-198` at f394042 (#202). The merge was clean (9abfb50). It brings in `agents/arceus_value/`, `agents/tinypolicy/value_{net,data,leaf,audit}.py`, their tests and step 3's results. It also brings main's #197 commits (9716368, bbb7ee8: `infra/`, `docs/modal.md`), which are on `value-net-198`'s base. None of them touches the runner or the agents.
- Checkpoint: `value_net.pt` of value net v0's run 20261211T060558Z, sha256 `d9afee96371df96ca6540bc0593d615422ffb1ae1b5964149e57eea33e55ca0c`. It came from a local copy of that run (no Modal pull), whose `report.json` is byte-identical to `results/value-net-v0-2026-12-11/report.json`.
- Settings: the same as step 3. `--engine local --workers 1 --matches 200 --seed 198300 --timeout 10`, Mewtwo (`v1-search`) as the benchmark, ArceusValue (`agents/arceus_value/agent.py`) in one arm and Arceus (`v2-pokechamp`) in the other.
- The arms ran **one after the other**, value arm first: 07:51:53–08:35:41Z, then 08:35:41–09:08:28Z. Step 3 ran them side by side. The 1-minute load average was sampled every 15 s during each arm.
- Before the run: `tests/test_agent_process.py` and the value net tests (`test_value_net`, `test_value_audit`, `test_value_smoke`) passed, 31 tests. A 5-battle smoke per arm (`smoke/`) played clean.
- `run.sh` plays both arms. `summarize.py` is step 3's script with the same analysis, but it reads the load average and the start and end times per arm. `windows.py` places each battle with a Mewtwo fallback in time (see below).

## Results

| | ArceusValue | Arceus |
|---|---|---|
| Wins against Mewtwo | 98/200, 49.0% (95% 42.2% to 55.9%) | 109/200, 54.5% (95% 47.6% to 61.3%) |
| Mewtwo fallbacks: `too_slow` / `no_known_opponent` / `engine_failed` | 10 / 5 / 0 (15 decisions in 6 battles) | 0 / 5 / 0 (5 decisions in 3 battles) |
| Arceus-side fallbacks, timeouts, random moves, exceptions, unplayed | 0, 0, 0, 0, 0 | 0, 0, 0, 0, 0 |
| Arceus decision latency, mean of the battles' means (max) | 344 ms (1,818 ms) | 258 ms (934 ms) |
| Load average, 1 minute: mean (min to max) | 8.9 (5.0 to 17.0), 175 samples | 7.4 (5.3 to 10.5), 131 samples |
| Mean turns | 28.9 | 26.7 |

**Paired by seed (200 seeds):** ArceusValue minus Arceus is −5.5 points (95% −14.3 to +3.3). ArceusValue won 35 seeds that Arceus lost, and Arceus won 46 that ArceusValue lost. McNemar exact p = 0.27.

**Without the 9 seeds that had a fallback in either arm (191 seeds):** 93 vs 103, 48.7% (41.7% to 55.7%) vs 53.9% (46.8% to 60.8%). The paired gap is −5.2 points (95% −14.2 to +3.7), with 33 vs 43 discordant seeds, McNemar p = 0.30.

The value net is still behind plain Arceus, in the same direction as in step 3, and the gap is again not significant.

## Mewtwo fallbacks and other load on the Mac

| Arm | Battle | Fallbacks | Played | Other load from this repo |
|---|---|---|---|---|
| ArceusValue | 15 | 1 `no_known_opponent` | between 07:51:53 and 08:04:37Z | probably session-2's test suite |
| ArceusValue | 16 | 1 `no_known_opponent` | between 07:51:53 and 08:04:37Z | probably session-2's test suite |
| ArceusValue | 35 | 10 `too_slow` | between 07:51:53 and 08:04:37Z | probably session-2's test suite |
| ArceusValue | 93 | 1 `no_known_opponent` | ended 08:14:24–08:14:29Z | none |
| ArceusValue | 126 | 1 `no_known_opponent` | ended 08:20:00–08:20:05Z | none |
| ArceusValue | 194 | 1 `no_known_opponent` | ended 08:34:24–08:34:34Z | none |
| Arceus | 137 | 3 `no_known_opponent` | ended 08:58:29–08:58:34Z | none |
| Arceus | 173 | 1 `no_known_opponent` | ended 09:03:51–09:03:56Z | none |
| Arceus | 199 | 1 `no_known_opponent` | ended 09:08:02–09:08:12Z | none |

Two other jobs from this repo overlapped the value arm: session-2's full test suite (about 07:55–08:04Z) and its 10-battle Arceus v Arceus dry run (about 08:04Z for 208 s, about 4 Showdown sim processes). Between 07:55 and 08:07:30Z the 1-minute load averaged 11.1 (50 samples, max 16.9), against 8.1 for the rest of the arm. Nothing else from this repo ran during the plain arm. Outside the repo, Civ VI and macOS's BTLEServer each used about one core the whole time. The Mercury editor used about half a core, and a pytest in another project used about one core around 08:03Z. One load spike, 17.0 at 08:23:25Z, had no known cause. No fallback fell in it.

The result lines carry no timestamps, so a logger recorded each arm's line count every 5 s from 08:04:40Z (`battle-times.txt`). With one worker, line k is battle k. Battles 1–51 of the value arm ended before the logger started, so battles 15, 16 and 35 can only be placed between the arm's start and 08:04:37Z. That span mostly overlaps session-2's test suite, so battle 35's 10 `too_slow` fallbacks probably fell inside it, though that isn't measured. Every other fallback is a `no_known_opponent`, where the next opponent Pokémon is unrevealed and the lookahead has nothing to simulate. It doesn't depend on timing.

## Compared with step 3 (same seeds, same settings, both arms side by side in one process per battle)

| | Step 3: ArceusValue | Step 3: Arceus | This run: ArceusValue | This run: Arceus |
|---|---|---|---|---|
| Wins | 86/200 | 100/200 | 98/200 | 109/200 |
| Mewtwo `too_slow` / `no_known_opponent` | 38 / 8 (46 in 19 battles) | 10 / 2 (12 in 5) | 10 / 5 (15 in 6) | 0 / 5 (5 in 3) |
| Arceus latency, mean | 394 ms | 335 ms | 344 ms | 258 ms |
| Load average, 1 minute, mean | 11.1 (both arms) | | 8.9 | 7.4 |
| Paired gap, ArceusValue minus Arceus | −7.0 points (−15.6 to +1.6), 32 vs 46, p = 0.14 | | −5.5 points (−14.3 to +3.3), 35 vs 46, p = 0.27 | |

- `too_slow` fallbacks fell from 38 to 10 in the value arm and from 10 to 0 in the plain arm. The 10 left all came in one battle, probably during session-2's test suite. This run can't say how much of the drop comes from the separate processes and how much from running the arms one after the other, since both changed and the load fell with them.
- Each arm won more than in step 3 on the same seeds: ArceusValue +6.0 points (95% −2.3 to +14.3, 42 vs 30, p = 0.20) and Arceus +4.5 points (−3.9 to +12.9, 41 vs 32, p = 0.35). Neither change is significant. Reruns on the same seed differ, because Mewtwo's lookahead stops on a 250 ms budget and both searches sample damage rolls, so a change of this size between runs is within noise.
- The excess Mewtwo fallbacks don't explain the value net's deficit. With them gone, and with the fallback seeds removed, ArceusValue still trails Arceus by about 5 points, as in step 3.
