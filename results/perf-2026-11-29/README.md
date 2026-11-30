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
