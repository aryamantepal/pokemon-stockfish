# Each agent in its own process: smoke run (#198)

The local runner (`--engine local`) now runs each agent, with its clock, in a Python process of its own (`arena/agent_process.py`). Before, the two agents of a battle decided on two threads of one Python process and shared the GIL, so one agent's Python work could stretch the other's decisions. In #198's step 3, on the same 200 seeds, Mewtwo fell back to the fast sim 46 times in 19 battles against Arceus with the value net, and 12 times in 5 battles against plain Arceus.

This is a smoke run only. It plays 20 battles of plain Arceus against Mewtwo on step 3's seed, to check that the runner works with the agents in their own processes and to count Mewtwo's fallbacks. **It can't show a change in the fallback rate.** On these 20 seeds, step 3's plain arm had no Mewtwo fallbacks either. Its 12 came in battles 76, 85, 137, 151 and 172.

## Result

| | Step 3, plain arm, battles 1–20 | This run, battles 1–20 |
|---|---|---|
| Mewtwo fallbacks: `too_slow` / `no_known_opponent` / `engine_failed` | 0 / 0 / 0 | 0 / 0 / 0 |
| Arceus fallbacks | 0 | 0 |
| Arceus timeouts, random moves, exceptions, unplayed battles | 0 | 0 |
| Arceus wins | 10 | 11 |
| Arceus decision latency (mean of the battles' means) | 397 ms | 257 ms |
| Arceus's slowest decision | 1.23 s | 0.95 s |
| Load average, 1 minute, mean | 12.0 (the whole time both arms ran) | 7.2 |

Arceus decided faster than in step 3. This run can't separate the two possible causes: the GIL is no longer shared, and the Mac was less loaded, since step 3 played a second arm at the same time. The battle logs don't record Mewtwo's latency.

The same seed gives the same teams and simulator rolls, but not the same battle. Both agents' searches depend on timing, so they diverge, and 9 of the 20 outcomes match step 3's.

For context, step 3's value-net arm had 3 Mewtwo fallbacks in its first 20 battles: 1 `no_known_opponent` in battle 1 and 2 `too_slow` in battle 16. To test whether the change removes the excess, rerun that arm; this smoke run doesn't.

## Setup

- main at 104bf8f plus this branch's change. One worker; seed 198300; `--timeout 10`, Arceus's hosted clock. Mewtwo keeps its own 250 ms search budget. The commands are in `run.sh`.
- Played 22:25:05 to 22:29:05 UTC on a 10-core Mac.
- Load average was sampled every 15 s, 16 samples. The 1-minute figure averaged 7.2 (range 4.4 to 8.8); the 5-minute figure averaged 5.1. The first sample, taken as the run started, was 4.4.
- Other jobs were running. Just before the start, two processes each used about one core: the macOS Bluetooth daemon (`BTLEServer`) and a Python process from another project.
- No Node process was left running after the run.

## Files

- `run.sh`: the commands as played.
- `arceus-plain.jsonl`: one record per battle, with each seat's fallbacks by trigger.
- `loadavg.txt`: the load samples.
- `start.txt`, `end.txt`: the run's start and end times.
