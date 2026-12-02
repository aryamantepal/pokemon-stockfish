# Invariants, bugs and how each is checked

This page lists every bug fixed on `main` up to #160, the invariant it broke, and the test that pins it; the
invariants the code relies on; and, for every module, the strongest method that applies to it. Nothing here is a
proof unless its row says PROVED and names the tool and the bounds.

Run the checks:

```bash
python -m pytest tests/property tests/formal -q          # default profile
HYPOTHESIS_PROFILE=thorough python -m pytest tests/property tests/formal -q   # deeper bounds and about 8x the examples
python scripts/prefix_check.py                            # bug tests against the code before each fix
```

The tools are in `requirements.txt`: `hypothesis`, `z3-solver`, `crosshair-tool`, `mypy`. The JavaScript property
tests need `npm install --no-save fast-check` in the repo root and skip without it. Tests that need Showdown
(`.showdown`, `SHOWDOWN_DIR`) skip without it.

## Methods, and what each label means

| Label | Meaning |
|---|---|
| **PROVED (Z3)** | The arithmetic is encoded in Z3 and the negation of the property is unsatisfiable for **all** values in the stated bounds. For float code the proof is about the real-number formula; a differential check in the same test pins the code to the formula. |
| **PROVED (CrossHair)** | CrossHair symbolically executed the real function and reported "Confirmed over all paths" for every input meeting the precondition. The test fails on a timeout, so a target cannot drop to "unchecked" unnoticed. |
| **PROVED (exhaustive)** | A finite domain checked in full (every boss lineup, all 18 x 18 types, every bounded event sequence). |
| **MODEL-CHECKED** | An explicit-state machine written in Python, every reachable state checked, and the real code driven with **every** trace up to the stated length and compared with the model after each step. Bounded by the trace length. No TLA+ (TLC is not installed and not needed for machines this small). |
| **TESTED (Hypothesis)** | A property over generated inputs, 60 examples per test in the default profile and 500 in `thorough` (unless the row says otherwise). Not a proof. |
| **TESTED (fast-check)** | The same, for the JavaScript in `deploy/`: 300 runs (3,000 in `thorough`) per property. |
| **TESTED (differential)** | Compared with an independent implementation: Showdown's own data and simulator, or the other language's copy. |
| **TYPED** | `mypy --strict` passes on the module. `tests/formal/test_mypy_baseline.py` keeps it that way. |
| **COUNTEREXAMPLE** | A property failed. The row says whether it was a bug (fixed, in its own commit) or a limitation (pinned in a test, not fixed). |
| **FIXED** | A bug found by this work and fixed in its own commit, with a regression test. |

What this does not cover: Showdown's simulator itself (large, external, not ours), and the strength of the search
agents. Nothing here proves SearchBot, Arceus or any LLM agent plays well. At most the tests show that they choose a legal
action, and that their evaluation behaves as documented. Win rates stay empirical (`docs/showdown-baselines.md`).

## The deep run

`HYPOTHESIS_PROFILE=thorough python -m pytest tests/property tests/formal` was run once (157 tests, all passed, 15 minutes on a machine at load 30):
101 Hypothesis tests ran 40,368 passing examples with no failure, fast-check ran 3,000 cases per property, the
TimedAgentWrapper model was checked against every trace of up to 8 events (about 1.6 million traces for each of K = 1, 2, 3), the guard
limiter and presence models against every trace of up to 6 operations, and CrossHair had 60 seconds per target.

CI time added by the default profile, measured on the same loaded machine: about 42 s for `tests/property` and 28 s for
`tests/formal` (the whole suite went from 674 tests in 51 s to 831 tests in 103 s).

## Found by this work

| | Where | What | Status |
|---|---|---|---|
| FIXED | `arena/cross_eval.py` `fit_ratings` | The Bradley-Terry fit raised "did not converge" on a plain two-agent record (21 wins, 27 losses). The Newton step tolerance (1e-8) was below what the objective can resolve in floating point, so the line search rejected every step. Tolerance is now 1e-6 and the line search ignores increases below float noise. | `tests/test_cross_eval_convergence.py`; fails on `4c27a4f` |
| FIXED | `deploy/arena-guard.js` `readWindowMs` | `ARENA_CHALLENGE_WINDOW_SEC=0.5` (any value under a second) floored to a 0 ms window, which counts no hits, so the limit silently turned off. It now falls back to the default, as `0` already did. | `tests/arena_guard_check.js`; fails on `4c27a4f` |
| FIXED | `arena/accounts.py` `load_accounts` | Python accepted any 64-character `tokenHash`; the JavaScript store (`parseStore`) requires 64 lowercase hex digits. A hand-edited row could stamp a league on results for a name the server did not treat as registered. Python now uses the same rule. | `tests/test_accounts_store_reader.py`; fails on `4c27a4f` |
| FIXED (A/B in `results/eval-monotone-2026-11-30/`) | `SearchBot.evaluate_state` | At -6 in attack, defence, Sp. Def and speed, the boost term (-1.2 x HP fraction) outweighed the Pokémon's own HP value, so more HP scored lower. The drop is now floored at `BOOST_FLOOR` = -1. | PROVED (Z3) `test_a_pokemons_evaluation_value_never_falls_as_its_hp_rises_once_drops_are_floored`; `test_evaluation_does_not_fall_as_hp_rises_when_every_stat_is_at_minus_6` |
| FIXED (A/B in `results/eval-monotone-2026-11-30/`) | `SearchBot._sweep_value` (#158) | The "newly KO'd by the opponent's raised attack" threshold made the score drop (by up to 0.4) when our HP rose across the point where the Pokémon would otherwise die in one hit anyway. A target now counts at every HP up to the highest one the boost newly KOs. | PROVED (Z3) `test_the_sweep_threat_is_a_single_step_that_only_falls_as_the_targets_hp_rises`; TESTED `test_evaluation_does_not_fall_as_hp_rises_across_a_sweep_threshold`, `test_newly_ko_ceiling_is_the_highest_hp_the_raised_attack_newly_knocks_out` |
| Not fixed, by design | `deploy/arena-guard.js` `limitsFromEnv` | A window of about 1e305 seconds overflows to infinity. Nobody sets that; the property is restricted to sane values. | |
| Not fixed, by design | `agents/pokechamp/prompts.py` `parse_score` | A score written as `6.1e-05` is read as 6.1 and so as 6.1%. The prompt asks for 1-100. | |
| Not fixed, by design | evaluation antisymmetry | `evaluate_state(a, b) == -evaluate_state(b, a)` is false: the opponent gets stand-in moves we do not, speed ties go against both, and the unseen-bench count uses our team size. Documented in the code. | |

The two SearchBot counterexamples were left pinned in the first pass because a fix changes how SearchBot and Arceus play. They are
fixed behind `SearchBot(monotone_eval=True)`, with the old evaluation kept as `monotone_eval=False` for the A/B run
(`results/eval-monotone-2026-11-30/README.md`). The old-behaviour tests (`test_the_old_evaluation_flag_keeps_both_counterexamples`)
go when the flag goes.

## Bug inventory

Every fix on `main` that I could identify from the 147 commits and 96 merged PR bodies (the subjects mention "fix" or
"bug" for about 27; the rest are in PR text). Pre-fix: **yes** means the test, run against the fix commit's parent (`scripts/prefix_check.py`),
fails there; **n/a** means the test needs an API the fix introduced, so it cannot run on the old code; **existing** means the
bug is covered by an example test that was already in `tests/`.

| PR / commit | Bug | Invariant broken | Test | Fails on pre-fix |
|---|---|---|---|---|
| #31 `0518ef2` | The replay log printed "Red's Red's Pikachu"; a species label kept its owner prefix twice | A label is a species with at most one owner tag | `test_prop_misc::test_bug_31_*` | not checked |
| #33 `956b976` | A typo in a species name (`Gyraods`) | Every lineup species and move exists in the dex | `test_prop_data::test_every_lineup_is_valid_against_the_dex` (exhaustive) | n/a |
| #36 `8500364` | Illegal Gen 9 movesets (Milotic's Moonblast, Magnezone's Volt Tackle) | No lineup move was removed in Gen 9; each substitution is in the set | same, plus the Showdown validator in `tests/test_trainers.py` | n/a |
| #39 `947d950` | The fast sim used expected damage, so 100 matches were 2 distinct games | Different seeds give different battles; one seed reproduces | `test_prop_sim::test_bug_39_*`, `test_a_battle_ends_consistently_and_is_reproducible_per_seed` | n/a (no `seed` argument before) |
| #39 `947d950` | Forfeit cascade after one slow call; a slow last move forfeited the next battle; reset held to the move clock | Forfeit exactly on K consecutive misses; any other call clears the run | `test_model_timed_wrapper` (MODEL-CHECKED, every trace up to length 5, 8 in `thorough`) | not checked (threads) |
| #49 `794e5fa` | `from_poke_env` crashed on a dict `weather`, a missing `terastallized`, and `None` opponent stats; opponent HP was a percentage | The conversion is total and HP is in [0, max], every stat >= 1 | `test_prop_state::test_bug_49_*` | not checked |
| #53 `02b33d8` | The sim shared one `BattleField` between both sides | Each side has its own field | `test_prop_sim::test_bug_53_*` | n/a |
| #66 `7f1f6fd` | HeuristicBot applied accuracy twice (a 70% move counted as 49%) | The chosen move maximises damage x accuracy | `test_bugs::test_bug_66_heuristic_bot_counts_accuracy_once` | **yes** |
| #66 `7f1f6fd` | The loader took an imported agent class before the file's own | The loaded class is defined in the file | `test_bugs::test_bug_66_loader_*` | **yes** |
| #72 `a36d153` | SearchBot raised when the opponent's active had fainted and no reply existed | Every choice is legal on any state | `test_prop_agents::test_searchbot_always_chooses_a_legal_action_on_the_fast_sim` | n/a (fixed before the PR merged) |
| #74 `45e2b18` | A lowercase Tera type crashed Showdown; a side with no live known Pokémon crashed the battle build | The simulator plays any state the engines can build | `test_bugs::test_bug_74_*`, `test_prop_sim` (Showdown) | **yes** |
| #75 `802b039` | The KO race ignored unrevealed opponent moves, so an opponent that had not attacked could never win it | An opponent with unrevealed move slots is not harmless | `test_bugs::test_bug_75_*` | **yes** |
| #84 `a11bf70` | Reserved names bypassed by case, spacing or trailing digits | A reserved name, however decorated, is refused from a remote IP | `guard_fastcheck.js` | n/a |
| #85 `5852735` | SearchBot Terastallized in every battle (holding Tera was free) | Tera is spent only for a gain above its cost | `test_prop_agents::test_bug_85_*` | n/a (`tera_cost` is the fix) |
| #88 `1c98384` | A disconnected username stayed taken for an hour | A dead, unregistered holder is reclaimed for the next login | `guard_fastcheck.js` (reclaimAddress), `tests/test_arena_guard_server.py` (existing, live Showdown) | n/a |
| #91 `548fae7` | Exceptions, no-action and illegal actions were not counted as random moves; a forfeit at reset looked clean | `random_moves >= timeouts`; counters equal the model's after every event | `test_model_timed_wrapper` | n/a |
| #94 `1ec4578` | A challenge in the wrong format to a long-timer bot was ignored | A hosted name serves exactly its variant's format | `test_prop_arena::test_hosted_copies_are_valid_unique_and_resolve_to_their_bot` | n/a |
| #99 `d41c28e` | (measurement) voluntary switches and KOs before moving counted from the protocol | Counters bounded by the protocol, role-symmetric, monotone | `test_prop_arena::test_switching_counters_*` | n/a |
| #110 `56f4f75` | Lookahead ignored turns out and the Protect streak (Fake Out repeated, chained Protect) | A first-turn move fails after turn 1 in the lookahead | `tests/test_showdown_sim.py::test_fake_out_*` (existing) | existing |
| #111 `dd98f11` | When every move was a no-op the first one won the tie, even with a good switch | A close switch beats an all-equal turn | `test_prop_agents::test_bug_111_*` | n/a |
| #114 `f7f02e0` | `parse_actions` dropped `shadowball (ghost, 80 BP)` and `roaringmoon ironhead`; flat leaf scores | A legal move named with extra words is found; the longer of two overlapping names wins | `test_bugs::test_bug_114_*` | **yes** |
| #118 `9eea573` | The LLM budget file raced between processes (a shared temp file) and each process capped alone | N concurrent adds lose nothing and leave no temp file | `test_bugs::test_bug_118_*` | **yes** |
| #119 `bc164be` | `None > 0` raised for a move with unknown PP; the battle limit was a fixed 600 s | A move with unknown PP is legal, 0 PP is not; the limit scales with the clock | `test_bugs::test_bug_119_*`, `test_prop_misc::test_bug_119_*` | **yes** (PP); n/a (limit) |
| #122 `f1392a1` | `parse_actions` keyed a move and its Tera twin by one name, so a bare name was the Tera move | A bare name is the plain move; `<move> tera` is the Tera move only when legal | `test_bugs::test_bug_122_*`, `test_prop_arena::test_a_move_followed_by_tera_*` | **yes** |
| #123 `fcec428` | Battles nobody played were recorded as losses; `_inflight` was read twice | Unplayed battles are out of the clean rate | `test_prop_arena::test_bug_123_*` | n/a (`unplayed` is the fix) |
| #127 `24c4811` | KO of the last *revealed* opponent ended the simulated battle as a win | A winner needs no live and no unseen Pokémon on the other side | `test_prop_engine::test_bug_127_*`, `test_crosshair` (`winner_rule`, PROVED) | n/a (`opponent_team_size` is the fix) |
| #128 `cc3b2d5` | A stepped view listed the opponent's active twice, with stale HP on the bench | The roster has one entry per species and the active is the live object | `test_bugs::test_bug_128_*`, `test_prop_engine::test_bug_128_*` | **yes** |
| #129 `65a4b99` | A revealed opponent move with unknown PP became 0 PP in the sim, so Showdown played its default | The move is played | `test_bugs::test_bug_129_*` | **yes** |
| #136 `62140f5` | `price_from_env` did not name the missing variable; cache pricing | Both price variables or neither; cache write 1.25x, read 0.1x | `test_prop_arena::test_bug_136_*` | n/a |
| #146 `8df241f` | (refactor) `clone_state` replaced `deepcopy` in the simulators | `clone_state(s) == deepcopy(s)`, aliasing kept, nothing shared | `test_prop_state::test_clone_state_*` | n/a |
| #151 `4917a84` | The opponent-set sampler ignored revealed items, abilities and Tera types | A sampled set agrees with what is revealed | `tests/test_showdown_sim.py` (existing sampler tests) | existing |
| #154 `fe6788f` | Bots exited when Showdown was not yet listening | `wait_for_showdown` returns true iff the server answers within the wait | `test_model_reconnect` (every up/down pattern of 8 checks) | n/a |
| #157 `865f18e` | The guard server test left the Arena config in the shared `.showdown` | (test infrastructure) | `tests/test_arena_guard_server.py` (existing) | existing |
| #158 `d5fb890` | A +2 setup sweeper was priced at 0.15 of a Pokémon | A raised attack never lowers its own side's score | `test_prop_agents::test_bug_158_*` | n/a (`sweep_value` is the fix) |

## Invariants by module

Examples: Hypothesis default 60 / thorough 500 per test. "All" means every element of a finite domain.

| Module | Invariant | Method | Bounds / examples | Result |
|---|---|---|---|---|
| `pkmn_engine/damage_calc` | Stat-stage multiplier is in [1/4, 4], monotone, strictly increasing on -6..6, clamped | PROVED (Z3) | all integers | holds |
| | Damage of a landing hit is >= 1 and monotone in power, attack, level, modifier; antitone in defence | PROVED (Z3) over the reals; code agrees with the formula on 2,000 draws | level, power, attack > 0; defence >= 1 | holds |
| | 0 for status moves and immunities, otherwise >= 1; a crit never does less; roll stays in the 0.85-1.00 band | TESTED (Hypothesis) | 60 / 500 | holds |
| | Paralysis halves speed, no other status changes it | TESTED | | holds |
| `pkmn_engine/data/type_chart` | 18 rows, entries in {0, 0.5, 2}, 8 immunities | PROVED (exhaustive) | 18 x 18 | holds |
| | Equals Showdown's type chart | TESTED (differential) | all 324 pairs | holds |
| `pkmn_engine/deterministic` | Residual damage keeps HP in [0, hp], hurts a live Pokémon by >= 1 | PROVED (Z3) and PROVED (CrossHair) | max HP 1..1000; Toxic stage 1..15 | holds |
| | Sleep lasts 1, 2 or 3 turns with probability 1/3 each | PROVED (exact rational enumeration) | | holds |
| | `battle_winner` rule (live or unseen Pokémon) | PROVED (CrossHair) | 0..6 alive, 0..6 team size | holds |
| | `step` is pure and deterministic per seed; conserves team size and species; HP in [0, max], no healing, no revival; PP untouched; status never overwritten; Toxic stage <= 15; no switch to a fainted target; views agree after the turn | TESTED (Hypothesis, wild states: 0 HP, no moves, unknown PP) | 60 / 500 | holds |
| | Full battle on `DeterministicEngine`: HP bounded, nobody revives, active is on the team, a decided battle has a side with none left | TESTED (stateful, `RuleBasedStateMachine`) | 40 battles x up to 25 turns | holds |
| `pkmn_engine/state` | `get_legal_actions`: no fainted or active switch target, no duplicate, no impossible Tera, a live active always has an action, Struggle only when nothing else is possible, forced switch offers only switches | TESTED | 60 / 500 | holds |
| | `clone_state` equals `deepcopy`, keeps aliasing, shares nothing mutable | TESTED | | holds |
| | `estimate_stat` equals the Random Battle stat formula, is monotone and >= 1 | PROVED (Z3, CrossHair), exhaustive over base 1..255 x level 1..100 | | holds |
| | `from_poke_env` total on fake poke-env objects | TESTED | | holds |
| `pkmn_engine/bosses` | Every lineup is valid against the dex and Showdown computes the same stats, types and moves | PROVED (exhaustive) and TESTED (differential) | 8 lineups x 3 level rules | holds |
| `pkmn_engine/showdown_sim` | `step` is pure, conserves teams, bounds HP, agrees on the winner and on the views | TESTED (Showdown) | 12 examples (each spawns a Node call) | holds |
| `agents/*` (reference bots) | The choice is legal on any state | TESTED | 60 / 500 | holds |
| `agents/v0_heuristic` | Move score counts accuracy once | TESTED | | holds |
| `agents/max_power` | Highest base power, then accuracy | TESTED | | holds |
| `agents/v1_search` | `_pick` returns the best Tera-adjusted action; Tera cost is a step function | TESTED and PROVED (CrossHair, `tera_cost`) | | holds |
| | Evaluation never falls as any Pokémon's HP on our side rises, and never rises as the opponent's does, at every stat stage and with raised attacks; a raised attack never lowers its own side | TESTED (every Pokémon, both sides, stressed at -6 and +2) and PROVED (Z3: the per-Pokémon value, and the sweep ceiling) | 120 / 500 | holds (the two earlier COUNTEREXAMPLES are fixed). Scope: a Pokémon that stays alive, HP >= 1 |
| `agents/pokechamp_nollm` | Choice is legal on the fast sim | TESTED | 4 (slow) | holds |
| `agents/pokechamp/prompts` | `parse_actions` returns distinct legal actions only; `parse_score` in [0, 1] | TESTED | | holds |
| `arena/runner` TimedAgentWrapper | Forfeit exactly on K consecutive misses, a hit clears the run, counters match | MODEL-CHECKED | K in {1, 2, 3}; all traces of 5 events over 5 (8 in `thorough`) | holds |
| `arena/runner` counters | Switching, Tera-turn and failed-move counters are bounded, role-symmetric, monotone | TESTED | | holds |
| `arena/runner` summary | Unplayed battles are out of the clean rate | TESTED | | holds |
| `arena/stats` | Wilson interval is in [0, 1] before clamping, contains the estimate | PROVED (Z3, over the reals, unclamped) | n >= 1, 0 <= wins <= n, z > 0 | holds |
| | Wilson monotone in wins, narrower with more data; z-test antisymmetric; Newcombe interval contains the difference and is antisymmetric | TESTED | | holds |
| `arena/cross_eval` | Ratings are finite, centred on 1000, permutation- and order-invariant; flipping every result negates them; more wins means a higher rating | TESTED | up to 4 agents, 30 games | holds after the fix (FIXED above) |
| `arena/leaderboard` | Games and wins add up, every table is sorted, order-independent, never raises on junk | TESTED | | holds |
| `arena/bots` | Names are valid, unique, resolve to their bot and format; copies respect `MAX_COPIES` | TESTED | | holds |
| `arena/llm` | Budget adds exactly, persists, caps exactly; price is linear; cache constants | TESTED | | holds |
| `arena/sim` | Seeded battles reproduce; winner matches the faint counts | TESTED | 25 | holds |
| `arena/accounts` + `deploy/arena-accounts.js` | Both read the same accounts from one file | TESTED (differential) | 60 files | FIXED (hex rule) |
| `arena/remote` | Reconnect backoff doubles to the cap; a refused login does not retry | MODEL-CHECKED | all runs up to 12 losses x 3 terminal outcomes | holds |
| `arena/server` | `wait_for_showdown` | MODEL-CHECKED | every up/down pattern of 8 checks, 4 waits | holds |
| `deploy/arena-guard.js` limiter | No IP exceeds its cap in any window; a refused concurrent connection still burns a rate slot | MODEL-CHECKED against the real JavaScript | all traces of 5 ops over 8 (6 in `thorough`) | holds |
| `deploy/arena-guard.js` | Folding, reservation, proof verification, limits parsing, reclaim | TESTED (fast-check, and Python vs JavaScript) | 300 / 3,000 per property | holds; one FIXED (window floor) |
| `deploy/arena-remote.js` presence | Online implies connected and fresh; a silent agent goes offline before it is dropped; an agent pinging on schedule is never dropped | MODEL-CHECKED against the real JavaScript | all traces of 5 ops over 7; all sweep offsets | holds |

## Coverage map: every module and its strongest method

"Existing" means the module is covered by the example tests that were in `tests/` before this work.

### `pkmn_engine/`

| Module | Method | Why not stronger |
|---|---|---|
| `action.py` | PROVED (CrossHair, `create_switch`), TESTED, TYPED | Strings (`strip`, `lower`) are beyond the solver's reach for `create_move` |
| `agent.py` | TESTED (existing), TYPED | The poke-env `Player` and the websocket need a live server |
| `bosses.py` | PROVED (exhaustive), TESTED (differential vs Showdown), TYPED | |
| `damage_calc.py` | PROVED (Z3), TESTED, TYPED | The float code is pinned to the proved formula by differential tests, not proved itself |
| `data/type_chart.py` | PROVED (exhaustive), TESTED (differential) | |
| `deterministic.py` | PROVED (Z3, CrossHair for the pure parts), TESTED (stateful), TYPED | `step` draws from a PRNG and mutates; no solver can reach it |
| `state.py` | PROVED (Z3, CrossHair for `estimate_stat`), TESTED, TYPED | `get_legal_actions` builds objects; Hypothesis only |
| `showdown_sim.py`, `showdown_sim.js` | TESTED (contract against Showdown), 6 mypy errors | Wraps Showdown's simulator: external, large, out of reach |

### `agents/`

| Module | Method | Why not stronger |
|---|---|---|
| `random`, `max_power`, `v0_heuristic` | TESTED, TYPED (clean) | Rule-based; the properties are the rules |
| `v1_search` | TESTED (+ PROVED `tera_cost`), 14 mypy errors | Sampled search: its strength is empirical |
| `arceus`, `arceus_cpu`, `pokechamp_nollm` | TESTED (legal action on the fast sim), existing; Arceus 2 mypy errors | Search over Showdown's simulator; strength is empirical |
| `pokechamp/` (`agent`, `prompts`, `search`, `fake_llm`), `pokechamp_ablation`, `pokechamp_deep`, `pokechamp_expectimax`, `pokechamp_mcts`, `pokechamp_tiebreak`, `pokellmon`, `setup_sweeper` | TESTED (prompt parsers), existing | LLM-driven or search-driven; behaviour depends on a model's replies |
| `mcts_nollm/` | existing only | Not touched here: another change is editing it |

### `arena/`

| Module | Method | Why not stronger |
|---|---|---|
| `runner.py` | MODEL-CHECKED (TimedAgentWrapper), TESTED | The thread timing itself is not modelled; the model replaces the thread call with its outcome |
| `stats.py` | PROVED (Z3, Wilson), TESTED, TYPED | |
| `cross_eval.py` | TESTED (+ one bug FIXED) | Numerical optimiser |
| `leaderboard.py`, `bots.py`, `trainers.py`, `envfile.py`, `ab.py`, `remote_agents.py`, `replay.py` | TESTED | Parsers and tables |
| `accounts.py` | TESTED (differential vs JS), FIXED | |
| `llm.py` | TESTED (budget, pricing) | Network transports are not tested |
| `remote.py`, `server.py` | MODEL-CHECKED (reconnect, wait) | The websocket loop needs a server |
| `serve.py` | TESTED (record helpers), existing | Accept loop needs a server |
| `sim.py` | TESTED (stateful engine, seeded battles) | |
| `run.py`, `round_robin.py`, `local.py` (+ `local_host.js`), `fidelity.py` | TESTED (`battle_timeout`), existing | Command-line and process orchestration against Showdown |

### `deploy/`

| Module | Method | Why not stronger |
|---|---|---|
| `arena-guard.js` | MODEL-CHECKED (limiter), TESTED (fast-check) | |
| `arena-remote.js` | MODEL-CHECKED (presence), TESTED (fast-check) | |
| `arena-accounts.js` | TESTED (fast-check, differential) | |
| `showdown-config.js` | existing (`tests/test_arena_guard_server.py`, live Showdown) | Hooks into Showdown's server internals; no model of those exists |
| `showdown-custom-formats.ts` | existing (list against the JSON lineups; Showdown's validator on every team) | |
| `install.sh`, `push.sh`, `firewall.sh`, `arena-secret.sh` | none | Side-effecting shell on a server; not verified |

### `scripts/`

| Module | Method | Why not stronger |
|---|---|---|
| `build_site_trainers.py`, `fit_evaluation.py`, `export_decisions.py` | existing (`test_site_trainers`, `test_bench_data`), 2 / 8 / 10 mypy errors | Data tooling |
| `check_set_sampler.py`, `build_dex_subset.mjs`, `random_sets.js` | none | One-off generators and checks |
| `prefix_check.py`, `prefix_check_real.py` | n/a | They run the bug tests on old commits |
| `setup_*.sh` | none | Installers |

### Typing

`mypy --strict` over `pkmn_engine`, `arena`, `agents`, `scripts`: **45 of 76 files pass**, including all of
`pkmn_engine` except `showdown_sim.py`. The rest are listed with their error counts in
`tests/formal/mypy_baseline.json` (31 files, 237 errors), and the ratchet test fails if any file gets worse. Most are missing
annotations in the LLM and benchmark code.
