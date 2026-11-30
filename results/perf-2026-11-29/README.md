# Search hot paths: profile, optimisations, measurements (2026-11-29)

Goal from the maintainer: "make this 100x faster, prove empirically". 100x is a target to measure against. This file
records what limits each path, what was changed, and the factor actually reached. Raw runs are in `raw/`.

## Method

* `scripts/bench.py` (fixed positions from `tests/golden/perf_positions.json`, fixed seeds, fixed sample counts so no
  time budget changes the work). Each repeat records wall time, this process's CPU, the CPU of its Node children
  (`ps`; `getrusage` misses live children) and the load average. Reports give median and IQR.
* The machine was shared the whole time (load average 4 to 33 on 10 cores). Before and after were therefore run
  interleaved (`bench.py ab`: base, new, new, base, ...), and the factors below are medians of those rounds.
  Absolute rates move with load; ratios between interleaved runs are the evidence.
* Correctness: `tests/test_perf_equivalence.py` compares engine steps, evaluations, SearchBot and Arceus decisions
  (actions and the float values behind them), `step_many` results and whole seeded battles with outputs recorded from
  origin/main 4c27a4f (`tests/golden/perf_golden.json`, recorded twice to confirm it is deterministic).

## Profile of 4c27a4f, before any change

cProfile for Python, `node --cpu-prof` for `showdown_sim.js` (replaying 1,884 captured pairs).

| path | where the time goes |
|---|---|
| `DeterministicEngine.step` | 63% in `clone_state` (two full copies per step: about 19 Pokémon and 52 moves copied), 10% `damage_calc`, rest spread thin |
| `SearchBot.evaluate_state` | spread over `calculate_damage` (35%), `get_type_multiplier`, `effective_types`, `hp_fraction`; no single hot spot |
| SearchBot / Arceus on the fast sim | the two above plus `clone_state` again |
| `ShowdownSimEngine.step_many` | 87% to 90% of the CPU is the Node process, about 1.0 ms per (ours, theirs) pair. Python is 10% to 13% (clone, `_apply`, evaluation) |
| inside Node (per pair) | 58% `turnLoop` (Showdown running the turn: `runEvent`, `findEventHandlers`, `getCallback` are 33% self time), 29% `build` (new `Battle`, `setPlayer`, `start`), the rest request building and JSON |

So for the two agents that matter (Mewtwo and Arceus, both on `ShowdownSimEngine`), the limiter is Showdown's own
battle simulation, which this change set does not reimplement (a reimplementation would not be bit-identical).
IPC and serialisation are not the problem (about 3% of the time): one `step_many` call already carries a whole
round of pairs.

## What changed (one commit each; every one passes the equivalence test)

1. `clone_state`: `dict.copy` instead of `update`, and `opponent=False` for `DeterministicEngine.step` and
   `ShowdownSimEngine.step_many`, which replace the opponent fields right after copying (`link_views`).
   `get_type_multiplier` and `PokemonState.effective_types` remember their answers; `calculate_damage` stops building a
   dict per call.
2. `DeterministicEngine.step` shares `MoveInfo` objects with its input (the fast sim never changes a move).
3. `DeterministicEngine.step` copies only the Pokémon a turn can change (the active one and the switch-in) and shares
   the bench. **Contract change:** a stepped state shares bench Pokémon and moves with its input, so callers must treat
   them as read-only. Nothing in the repo edits a state it did not copy (checked by grep; the full suite passes).
4. `showdown_sim.js` plays a forced switch-in once per request (the other side's choice is never read).
5. `tests/test_arena_guard_server.py` stopped sitting out whole timeouts (see "Test suite").

## Results

Before is origin/main 4c27a4f, after is this branch. `scripts/bench.py ab`, 5 rounds, alternating who goes first. Machine
load average was **45 to 53 during these runs** (other agents' Showdown simulations; 10 cores), so wall rates are
squeezed and noisy. The **CPU column is the comparison to trust**: CPU seconds of this process plus its Node children,
which do not stretch with queueing. Full table with IQRs: `final-table.md`; raw runs: `raw/final/`.

| path | work | before (CPU rate) | after (CPU rate) | speedup CPU | speedup wall |
|---|---|---|---|---|---|
| `DeterministicEngine.step` | 2,890 steps/run | 31.7k steps/s | 88.9k steps/s | **2.8x** | 1.9x |
| `clone_state` | 320 clones/run | 32.7k/s | 70.5k/s | 2.2x | 1.1x |
| `SearchBot.evaluate_state` | 9,700 evals/run | 52.4k/s | 53.5k/s | 1.0x | 1.15x (noise) |
| SearchBot decision, fast sim (4 samples) | 16 decisions, 1,540 steps | 200 /s | 406 /s | **2.0x** | 1.8x |
| Arceus decision (depth 2), fast sim | 8 decisions, 3,042 steps | 47.6 /s | 104.6 /s | **2.2x** | 2.0x |
| Mewtwo vs Alakazam battles, fast sim | 6 battles | 24.5 /s | 42.4 /s | **1.7x** | 2.4x |
| `ShowdownSimEngine.step_many` | 628 steps | 648 steps/s | 681 steps/s | 1.05x | 0.9x (noise) |
| SearchBot decision, Showdown (4 samples) | 16 decisions, 3,232 steps | 4.2 /s | 4.2 /s | **1.0x** | 0.9x |
| Arceus decision (depth 2), Showdown | 8 decisions, 7,160 steps | 1.1 /s | 1.2 /s | **1.0x** | 1.0x |
| local battles, Mewtwo vs Alakazam (Showdown) | 4 battles | 0.2 /s | 0.2 /s | **1.0x** | 0.9x |

**The 100x target was not met.** The best factor is 2.8x, on the fast sim's step. The two agents that matter for
strength, Mewtwo and Arceus, play on `ShowdownSimEngine`, and their cost is 90% Showdown's own simulation inside
Node (above). No change that leaves results bit-identical touched that, so those paths did not move: the Python share
of the CPU fell from 11.6% to 10.1% (Arceus) and from 9.7% to 8.0% (SearchBot): Python CPU 0.82 s to 0.68 s, Node 6.22 s
to 6.05 s per 8 Arceus decisions. Engine steps per decision are the same before
and after because the results are the same.

## Equivalence

`tests/test_perf_equivalence.py` (10 tests, about 45 s) compares the current code with `tests/golden/perf_golden.json`,
recorded from 4c27a4f and checked identical across two recordings. It covers: `DeterministicEngine.step` for every
legal action against every reply over 16 positions (289 steps, a hash of both whole post-turn states including
aliasing, one engine so RNG consumption order counts, and the engine's RNG state afterwards); `evaluate_state` and its
components on those results and on the positions; SearchBot decisions with their per-action float values on the fast
sim (16) and on Showdown (first 6); Arceus decisions with the depth-2 values (first 6); `ShowdownSimEngine.step_many`
on 740 results (seeded and unseeded rounds, with the sampled opponent sets); four seeded fast-sim battles (protocol
hashes); and two seeded local Showdown battles, Mewtwo (62 turns) and Arceus (19 turns), as full protocol hashes.
`python scripts/perf_golden.py check tests/golden/perf_golden.json` also runs all 16 positions. The captured
1,884-pair request stream gave the same md5 from `showdown_sim.js` before and after.
Positions are real states from seeded local battles (turn 1 to 8, three forced switches, tera available on six).

## Test suite

`python -m pytest -q`, no xdist. Before: 690 passed in **257 s** (load average 8 to 16). After: 700 passed (the ten
new tests) in **155 s** (load average **54**, so the true gain is larger). Cause: `tests/test_arena_guard_server.py`
took 204 s of the 257 s. 177 s of that was blocking in `recv`: `collect()` without a marker always sat out its whole
timeout, so each of 48 logins waited 1.5 s, and each refused `/arenaregister` waited 10 s for a popup that a refusal
never sends. It now returns on the first message and stops on a popup or an error reply. The file runs in 71 s
(14 tests, same assertions, run alone at load 30). Still slow: `test_a_poke_env_player_logs_in_with_its_token` (20 s, poke-env
start-up plus a 3 s wait that a wrong token is refused) and the fixed 0.6 s and 0.5 s "settle" reads, which exist to
check that nothing else arrives and were left alone.

## The Mewtwo strength check was not run validly

Asked for: Mewtwo-new vs Mewtwo-old at the 500 ms clock, 200 battles, Wilson interval. I started it (both arms
concurrently from separate checkouts, same seed, `scripts/ab_counting_mewtwo.py` logging engine steps per decision) and
stopped it after about 70 battles. The machine was at load average 50 to 65, a Showdown pair cost 45 ms instead of
1 ms, and roughly half of all decisions in both arms fell back to the fast sim before taking any engine step
("lookahead engine too slow"). Win rates from that run (base 24/30, new 21/39) measure the load, not the code, and
are not evidence either way. What the other measurements do say: Mewtwo's decision is the Showdown rounds that fit in
250 ms, those cost the same CPU before and after (1.0x above), so rounds per decision, and with them strength, should
not move; the change is too small to see in 200 battles even on a quiet machine (a 2% change in rounds would need
thousands). To run it when the machine is quiet:

```
AB_LOG=ab_new.jsonl python -m arena.run --challenger scripts/ab_counting_mewtwo.py --benchmark v0-heuristic \
  --engine local --matches 200 --workers 3 --seed 7      # run once here and once in a checkout of 4c27a4f
```

## What did not work (Node side, all measured against the captured 1,884-pair stream, outputs equal each time)

* One shared `Format` object for every `Battle` (skips Showdown's format lookup and rule-table rebuild): CPU 1.02x, noise.
* Build each position's `Battle` once and clone with `toJSON`/`fromJSON`: bit-identical, but 0.95x (slower than building).
* Patching `Battle.getCallback` (12% self time in the profile): 1.01x.
* V8 flags (`--max-semi-space-size`, `--single-threaded`, `--no-opt`): within run-to-run noise.
* Skipping duplicate pairs: only forced switches are exact duplicates; 8.6% of captured results were identical and the
  committed dedupe covers the forced-switch part (about 2% in the captured stream).

Not done: overlapping Python evaluation of round k with Node simulating round k+1 (at most 8% to 10% wall, and an
extra round would consume an engine seed the time-budgeted SearchBot would not have used, so it is not bit-identical
there); sharing `MoveInfo` between `ShowdownSimEngine` results (Python is 8% to 10% of that path); a compiled
(Cython/mypyc/numba) fast sim (the fast sim is not on the Showdown path that Mewtwo and Arceus use, and 2x to 3x here
came from copying less, not from interpreter speed). Getting Showdown paths past 1.1x would need a different
simulator, which cannot be bit-identical.
