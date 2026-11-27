# The local runner against the server path: fidelity and speed (2026-11-26, $0)

`--engine local` (`arena/local.py`, `arena/local_host.js`) plays real Showdown battles with no server and no websocket. Showdown's own `BattleStream` runs in a Node process, each side's poke-env `Battle` gets only the lines that side's websocket would carry (its `|split|` view and its `|request|`), and the agent's `BattleState` comes from the same `BattleState.from_poke_env` the server path uses. The clock and forfeit rules are `TimedAgentWrapper`'s. `--workers N` plays N battles at once, each in its own Python process with its own Node process.

Machine for every run here: Apple M5 (4 performance and 6 efficiency cores), 24 GB, macOS 26.5.2, Node 26.5.0, Python 3.14.7, poke-env 0.16.1, Showdown 3a766f2cf. The server path played on a private Showdown server on port 18123 (`cd .showdown && node pokemon-showdown start --no-security 18123`). macOS's `BTLEServer` held one core at about 100% the whole time.

## Fidelity

The same agent pair played 300 battles through each path. `compare.py` makes the tables: Wilson 95% intervals, a pooled two-proportion z-test against the server run, and a Welch z-test on turns.

**Pair A, Heuristic (`v0-heuristic`) against Random, 500 ms clock** (`fidelity.sh`):

| run | battles | Heuristic wins | win rate (Wilson 95%) | vs server z, p | turns (mean, SD) | vs server z, p | timeouts | random moves | exceptions |
|---|---|---|---|---|---|---|---|---|---|
| server | 300 | 293 | 97.7% (95.3–98.9%) | — | 22.5, 12.2 | — | 0 | 0 | 0 |
| local, 4 workers | 300 | 297 | 99.0% (97.1–99.7%) | +1.28, 0.20 | 22.0, 11.7 | −0.53, 0.60 | 0 | 0 | 0 |

**Pair B, Mewtwo (`v1-search`) against Heuristic, 500 ms clock**, one run at a time (`fidelity2.sh` for the first two rows, the last step of `fidelity.sh` for the third):

| run | battles | Mewtwo wins | win rate (Wilson 95%) | vs server z, p | turns (mean, SD) | vs server z, p | Mewtwo mean / max decision | timeouts | fast-sim fallbacks |
|---|---|---|---|---|---|---|---|---|---|
| server | 300 | 247 | 82.3% (77.6–86.2%) | — | 23.2, 9.8 | — | 230 / 303 ms | 0 | 0 |
| local, 1 worker | 300 | 238 | 79.3% (74.4–83.5%) | −0.93, 0.35 | 22.4, 9.6 | −0.96, 0.34 | 231 / 266 ms | 0 | 0 |
| local, 4 workers | 300 | 240 | 80.0% (75.1–84.1%) | −0.73, 0.46 | 23.2, 10.3 | −0.01, 0.99 | 224 / 283 ms | 0 | 0 |

- **No measured difference** in win rate or turns between the paths, in either pair. Neither path had a timeout, random move, agent exception or stalled battle.
- **Decision times match.** Mewtwo's mean decision was 224–231 ms on every path, and nothing fell back to the fast sim.
- **Load changes Mewtwo, on both paths.** In `fidelity.sh` the server run and a one-worker local run of pair B played at the same time. Mewtwo fell back to the fast sim in 3,752 decisions on the server path and 2,964 locally (about half its moves), and won 208/300 (69.3%) on both. The four-worker run that came straight after had no fallbacks, so the two runs alone did not use enough CPU to explain it. The cause was not found. A hypothesis: other work on the machine (another agent's Showdown server started at 16:42, during these runs). What it shows: a Mewtwo measurement is only good with its fallback count next to it, which is why the local runner writes `challenger_fallbacks` and `benchmark_fallbacks` into each result line.

The raw results are `fid-*.jsonl` and their logs `fid-*.out`:

```bash
results/fast-runner-2026-11-26/fidelity.sh     # pair A, then pair B (server and 1 worker together), then pair B on 4 workers
results/fast-runner-2026-11-26/fidelity2.sh    # pair B again, server then 1 worker, one at a time
cd results/fast-runner-2026-11-26
python compare.py server=fid-b-server-alone.jsonl:fid-b-server-alone.out local1=fid-b-local1-alone.jsonl:fid-b-local1-alone.out local4=fid-b-local4.jsonl:fid-b-local4.out
```

## Speed

`speed.py` times one `arena.run` command per row, from launch to exit (so it includes starting the worker processes and Node), and appends a line to `speed.jsonl`. Rows ran one after another, 21:31 to 22:16 on 2026-11-26, top to bottom. The machine was not quiet: besides `BTLEServer`, an Ollama server for another project used about a quarter of a core, WindowServer up to half a core, and other sessions were working. The load average before each row is in `speed.jsonl`.

**Mewtwo against Heuristic, 500 ms clock:**

| path | workers | battles | wall | battles per hour | Mewtwo mean / max decision | Mewtwo fast-sim fallbacks | timeouts |
|---|---|---|---|---|---|---|---|
| server | 1 | 30 | 193 s | 561 | 226 / 411 ms | 4 | 0 |
| local | 1 | 30 | 205 s | 527 | 227 / 263 ms | 0 | 0 |
| local | 2 | 40 | 115 s | 1,251 | 204 / 512 ms | 83 | 1 |
| local | 4 | 60 | 86 s | 2,508 | 192 / 610 ms | 72 | 1 |
| local | 8 | 120 | 79 s | 5,447 | 139 / 679 ms | 2,955 | 9 |

**Arceus against Mewtwo, 10 s clock** (Arceus with its default two Node simulator processes):

| path | workers | battles | wall | battles per hour | Arceus mean / max decision | Mewtwo fast-sim fallbacks | timeouts |
|---|---|---|---|---|---|---|---|
| server | 1 | 10 | 506 s | 71 | 1,046 / 5,368 ms | 87 | 0 |
| local | 1 | 10 | 143 s | 252 | 343 / 718 ms | 0 | 0 |
| local | 2 | 16 | 430 s | 134 | 1,358 / 4,361 ms | 25 | 0 |
| local | 4 | 24 | 360 s | 240 | 1,708 / 6,582 ms | 253 | 0 |
| local | 8 | 48 | 490 s | 353 | 2,413 / 10,011 ms | 1,217 | 1 |

- **One worker plays as fast as the server path** for Mewtwo against Heuristic (527 and 561 battles an hour, the same decision times). The runner's gain is the parallel workers, not a faster battle.
- **Mewtwo against Heuristic scales to 4 workers:** 4.8× the server path. Mewtwo starts to fall back to the fast sim at 2 workers (about 2 decisions in 100), and at 8 it plays most moves on the fast sim, which makes it a weaker bot. Keep Mewtwo runs at 4 workers or fewer on this machine, and read the fallback column.
- **Arceus against Mewtwo does not scale here.** Each battle keeps four processes busy while both bots search (the worker's Python, which runs both agents, Arceus's two Node simulators and Mewtwo's), so two battles already overfill the 4 performance cores: Arceus's decisions slowed 4× from 1 to 2 workers, and 8 workers gave 1.4× the battles of 1. The rows are 10 to 48 battles each, and the external load varied between them, so read them as a rough shape. The server row played 3.5× fewer battles an hour than the one-worker local row, with decisions 3× slower, which this data cannot explain (the load average was 28 when it started, after the 8-worker row). For Arceus measurements, `ARCEUS_SIM_WORKERS=1` and 1 or 2 workers keep Mewtwo's fallbacks near 0.

```bash
python results/fast-runner-2026-11-26/speed.py --server localhost:18123   # every row: both pairs, server and 1, 2, 4, 8 workers
```

## Trainer formats

`trainer_smoke.py` plays 4 battles of Heuristic against Random in `gen9trainerbluerblv50` with the lineup's team on both sides: 4/4 won, 23.5 turns, no errors or illegal actions. Team preview gets a random order, as poke-env's `Player.random_teampreview` gives on a server, without asking the agent or starting its clock.

## Failures and seeds

- A battle that fails inside the runner (the Node host crashes or replies with an error, or poke-env can't parse a line) is logged, counted in `stalled_battles` and left out, as on the server path. The worker starts a fresh Node host and the series goes on.
- Every battle's PRNG state (four 16-bit words) and each side's team seed are drawn from one mixed stream (`random.Random`), seeded from `--seed` and the battle's index, or at random without `--seed`. The first version put a 31-bit seed into two of the four words and fixed the other two, so all battles shared the low half of their PRNG state. The fidelity and speed runs above used that version. Their teams were all different and their results matched the server path's, so no effect was seen, but the new seeds remove the shared state.

## Known gaps

- `--seed` fixes the simulator's randomness (teams, damage rolls, speed ties). Agents with their own unseeded randomness still vary, so two seeded runs are not identical battle for battle.
- The fast-sim fallback counts cover the agents that log "using the fast sim" (Mewtwo, and Arceus when Showdown's sim rejects a position).
