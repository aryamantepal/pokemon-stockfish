# Dead-code audit, 2026-11-30

Goal: delete as much code as can go without breaking anything, and prove it. The base is `2816bac` (main after #162).
Every deleted file is still there at that commit: `git checkout 2816bac` reproduces any deleted agent exactly as the
results folders ran it.

This README is the evidence the deletions rest on. It was committed before the first deletion. The "After" section at the
end is filled in by the last commit.

## Method

All of this is free (no network, no paid API). `LANGFUSE_HOST=` empty.

| Step | Tool | Output kept here |
|---|---|---|
| Import graph from every kept entry point | `reach.py` (ast; follows lazy imports and `agents/<x>/agent.py` path strings) | `inventory-before.tsv` (module rows) |
| Function and class level: used anywhere, used only by tests, used nowhere | `vulture --min-confidence 60`, with and without `tests/` | `inventory-before.tsv` |
| Line coverage of the live paths | `coverage run -m pytest` (856 tests), plus `battle_hashes.py` (seeded in-process local-Showdown battles for every kept agent) plus `coverage_battles.py` (ArceusCPU, MCTSNoLLM) plus `arena.run --engine fast-sim` for every agent id | `coverage-before.txt` |
| Before/after behaviour | `battle_hashes.py`: outcome, turns and a digest of the whole protocol per seeded battle, for random, max-power, v0-heuristic, v1-search, v2-pokechamp (Arceus) and pokechamp_nollm, on Showdown's simulator and (the first four) on the fast sim | `battle-hashes-before.json` |
| Entry points still start | `verify_cli.py`: `arena.serve.main` for all 20 hosted usernames (5 bots, plain and Long, copies 1 and 2), `arena.run` for every agent id, `--help` of every public CLI | `verify-cli-before.txt` |
| Line counts | `count_lines.py` (tracked .py .js .ts .mjs .sh, not results/ or docs/; tests are everything under `tests/`) | |

Entry points treated as live (`reach.py`, `LIVE_ROOTS`): everything the hosted Arena imports (`arena.bots`, `arena.serve`,
`arena.trainers`, `deploy/`), the remote runner and PokeChamp (`arena.remote`, `arena.remote_agents`, `arena.llm`,
`agents/pokechamp`), the public interface (`pkmn_engine`, `arena.run`, `arena.round_robin`, `arena.cross_eval`, `arena.ab`,
`arena.local`, `examples/challenge_bot.py`), the reference agents (random, max_power, v0_heuristic, v1_search, arceus,
arceus_cpu, pokechamp_nollm) and `agents/mcts_nollm`, which is kept untouched because other work is editing it.

## What the evidence says

The live code is already well exercised and has almost no dead code in it.

| Status of a module | Modules | Lines | Statement coverage |
|---|---|---|---|
| live (reachable from a kept entry point) | 51 | 8,141 | **93.2%** (308 of 4,548 statements not run) |
| test-only (nothing live imports it) | 19 | 1,525 | 83.9% |
| unreferenced (nothing imports it) | 12 | 1,626 | 42.7% (scripts and CLIs run by hand) |

Symbols (classes, functions, methods; vulture, by name): 462 live, 98 used only by tests, 89 used nowhere. Most of the
last two are the experimental agents and CLI `main` functions. In live modules vulture finds only attributes that are set
and never read (dataclass fields, a capability flag), listed below.

Whole-suite baseline at `2816bac`: 855 passed, 1 skipped, 1 failed, in 4 min 50 s. The failure is
`tests/test_perf_equivalence.py::test_seeded_local_showdown_battles_replay_identically`. It fails only under load:
the machine's load average was above 60, SearchBot's per-round time cap (`ROUND_CAP_S`) tripped, and it dropped to the
fast sim for some decisions ("lookahead engine too slow"). The same file run alone passes (10 of 10). `battle_hashes.py`
sets `ROUND_CAP_S` to infinity for that reason, and its output was identical across two runs and identical under
`coverage run`.

## Experimental agents

None is hosted (`VARIANTS` and `REMOTE_AGENTS` list only the five reference bots and PokeChamp), and nothing live imports
any of them. Each is imported only by its own tests. Results stay in `results/`. Reproduce any agent with
`git checkout 2816bac`.

| Agent | Lines (code + tests) | Referenced in | Decision |
|---|---|---|---|
| `pokechamp_expectimax` | 70 + 73 | `docs/invariants.md` | delete |
| `pokechamp_deep` | 194 + 130 | `docs/invariants.md` | delete |
| `pokechamp_mcts` | 214 + 64 | `docs/showdown-baselines.md`, `results/mcts-2026-11-17/` (its two scripts import it) | delete |
| `pokechamp_ablation` | 90 + part of two test files | `docs/showdown-baselines.md`, `AGENTS.md` (prose), `results/pokechamp-ablation-*`, `-leaf-models-*`, `-leaf-diagnostic-*`, `-phase1-*`, `-propose-abyssal-*` | delete |
| `pokechamp_tiebreak` | 267 + 234 | `docs/showdown-baselines.md`, `results/pokechamp-tiebreak-*` (2 runs) | delete, with the root-trace fields only it read (`DecisionTrace.pair_values`, `root_replies`, `leaves`) |
| `pokellmon` | 210 + README + 123 | `README.md`, `AGENTS.md`, `NOTICE.md`, `docs/showdown-baselines.md`, `results/pokellmon-*` (2 runs, their `run.py` import it) | delete |
| `setup_sweeper` | 68 | `docs/invariants.md`, `results/setup-sweeper-eval-2026-11-27/` (used as an opponent through `arena.ab`) | **kept**: the eval-monotone A/B (2026-11-30) plays against it |
| `pokechamp_hybrid` | not on main | branch `pokechamp-hybrid`, commit `e91de87` | nothing to delete |
| `mcts_nollm` | 112 + 230 + 246 tests | `docs/invariants.md`, `results/mcts-nollm-2026-11-29/` | **kept**: other work is changing it |

The scripts in `results/` that import a deleted agent (`mcts-2026-11-17/mcts_*.py`, `pokellmon-*/run.py`, the
`--challenger agents/pokechamp_ablation/...` lines in the ablation and phase-1 `run.sh` files) stop running on main.
They are records of runs, not tools. Check out `2816bac` to run them.

## Scripts

| Script | Used by | Decision |
|---|---|---|
| `scripts/check_set_sampler.py` | `docs/invariants.md` only; a one-off check for #140 | delete |
| `scripts/prefix_check_real.py` | `docs/invariants.md` only; hard-codes one commit (`4c27a4f`) | delete |
| `scripts/ab_counting_mewtwo.py` | the command in `results/perf-2026-11-29/README.md` | keep: the perf work from two days ago reruns it |
| `scripts/bench.py` | `results/perf-2026-11-29/`; perf work is active | keep |
| `scripts/perf_golden.py` | `tests/test_perf_equivalence.py` | keep: it is the safety net |
| `scripts/prefix_check.py` | `tests/property/test_bugs.py`, `docs/invariants.md` | keep |
| `scripts/fit_evaluation.py`, `scripts/export_decisions.py` | documented in `README.md`; tested by `tests/test_bench_data.py`; `agents/v1_search` cites the first | keep |
| `scripts/build_site_trainers.py`, `build_dex_subset.mjs`, `random_sets.js`, `setup_*.sh` | generate or install things the site and tests need | keep |

## Dead attributes in live modules

`DecisionTrace` fields only the tiebreak agent read; `Roles.parallel_safe` (only the deep agent read it);
`ShowdownSimEngine.accepts_chunk_seed` (set, never read, since #85).

## Kept on purpose, although nothing live imports it

`arena/leaderboard.py` is the Python specification of the front page's JavaScript board (the page's comments say "same
rules as arena.leaderboard"), and `tests/test_leaderboard.py` and the property tests pin both to it. `arena/fidelity.py` is
the engine-fidelity harness documented in `docs/engine-fidelity.md`. `agents/pokechamp/fake_llm.py` is the stand-in the
PokeChamp tests use. `arena.accounts.attach_token_login` and `arena.bots.roster_from_env` are called from `deploy/`
and the docs, not from Python modules.

## Deletions

Lines are from `git diff --shortstat` of each commit, outside `results/`.

| Commit | What | Lines |
|---|---|---|
| `25b3bb7` | `pokechamp_deep`, `pokechamp_expectimax`, `pokechamp_mcts` and their tests | +4 / -765 |
| `0e5bef4` | `pokechamp_ablation`, `pokechamp_tiebreak`, their tests, and the search hooks only they and the deep agent used (`DecisionTrace.pair_values`, `root_replies`, `leaves`; `Roles.parallel_safe`) | +1 / -616 |
| `e11e726` | `pokellmon` (agent, knowledge, smoke script, README) and its tests; the mentions in `README.md`, `AGENTS.md`, `NOTICE.md` | +2 / -431 |
| `e397b4d` | `scripts/check_set_sampler.py`, `scripts/prefix_check_real.py` | +3 / -143 |
| `89f769b` | `ShowdownSimEngine.accepts_chunk_seed` | -1 |
| `147cbdd` | docs point at this README; mypy ratchet lowered | +5 / -3 |

`setup_sweeper` was deleted and then restored (`41edf38`): the monotone-evaluation A/B on branch `eval-monotone` plays
against it, so it stays until nothing measures against it.

## After

At `41edf38`, with `.showdown` installed, load average 10 to 31 during the run:

| Check | Before (`2816bac`) | After |
|---|---|---|
| Full suite, `python -m pytest -q` | 855 passed, 1 skipped, 1 failed (the load flake above) | **801 passed, 1 skipped**, 3 min 30 s |
| `battle_hashes.py` (16 seeded battles: 6 agents on Showdown's simulator, 4 on the fast sim) | `battle-hashes-before.json`, digest `37f65a89e72dba2f` | `battle-hashes-after.json`, **byte-identical** |
| `verify_cli.py` | 20 hosted usernames, 7 `--help`, 1 import: all ok | the same 28 ok, plus the 8 `arena.run` smoke battles: **0 failed** (`verify-cli-after.txt`) |
| Tracked code lines (`count_lines.py`) | 13,283 non-test + 13,409 tests = 26,692 | 12,084 + 12,764 = **24,848** (-1,844; -1,199 non-test, -645 tests) |

The tests that went are the deleted agents' own tests. No kept test changed except `tests/test_pokechamp.py` and
`tests/test_pokechamp_depth2.py`, which lost the cases that imported a deleted agent.

What is left that nothing live imports is listed under "Kept on purpose" and in the scripts table, each with its reason.
The function-level inventory finds nothing else to remove in live modules: the remaining test-only symbols
(`arena.bots.is_hosted_username`, `boss_username`, `arena.leaderboard`) are Python specifications of rules the
JavaScript in `deploy/` implements, pinned by tests.
