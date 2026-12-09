# Decision-level evals for PokeChamp and other LLM agents

Part of #159. Win rate over whole battles needs hundreds of games to see a 5-point change and does not say which
decision went wrong. These evals give one of PokeChamp's three LLM roles (`Roles` in `agents/pokechamp/search.py`) a
recorded position and check its output against a saved answer. No model grades anything: every check is a custom
assertion (legal, recall, ordering, repeat noise).

## Run

Run from the repo root. The eval tests are skipped unless you pass `--run-evals`, so a plain `pytest` does not run them
and never calls a model. Name `tests/evals` on the command line: the options live in that folder's `conftest.py`.

```bash
export SHOWDOWN_DIR=.showdown LANGFUSE_HOST=      # the Showdown checkout; Langfuse stays off
PYTHONPATH=$PWD pytest tests/evals --run-evals --eval-backend heuristic --eval-out results/pokechamp-evals-<date>
PYTHONPATH=$PWD pytest tests/evals --run-evals --eval-tag propose --eval-tag predict ...   # some tags only
```

| option | meaning |
|---|---|
| `--eval-backend heuristic` | the no-LLM baseline (default, free, about 25 s) |
| `--eval-backend llm:<provider>/<model>` | PokeChamp's own `candidate_actions`, `opponent_actions` and `evaluate_leaf` over that model |
| `--eval-tag T` | `propose`, `predict`, `evaluate`, `legality`, `known-failures`, `replays` or `tera`; repeatable |
| `--eval-repeats N` | scores per evaluated position (default 2), for the repeat-noise check |
| `--eval-out DIR` | write `report.md`, `summary.json` and `cases.jsonl` (every case with its raw replies) |
| `--eval-strict` | fail the pytest test on a missed case; by default a miss is recorded and the run goes on |
| `--eval-allow-spend`, `--eval-max-usd N` | required for a paid model. The maintainer decides when; see below |

`pytest tests/evals` without `--run-evals` still runs `test_eval_harness.py`: the metrics, the fixture integrity, the
report, the LLM backend over `FakeLLM`, and the spend guard. These use no model and no simulator.

## Cost and safety

* A model backend never loads `.env.local`. Put the provider's key in the shell environment yourself.
* A paid model (anything with a price in `arena/llm.py`) is refused without `--eval-allow-spend` and a positive
  `--eval-max-usd`, which becomes the client's `DailyBudget`. The header prints the estimated call count first. A free
  provider (`ollama`, `nvidia`) needs neither.
* Langfuse is off (`LANGFUSE_HOST` is emptied in `conftest.py`). Every prompt and reply still goes to
  `logs/llm/<date>/` through `arena/llm.py`, which is the trace store.
* About 300 model calls for the full suite at `--eval-repeats 2` (propose 25, predict 30, evaluate 160, legality 70,
  known-failures 17). `pytest` prints the per-tag estimate in its header.

## Tags and fixtures

188 saved positions, 136 cases (`fixtures/ground_truth.json`; positions in `fixtures/fixtures.pkl`).

| tag | cases | what is checked | ground truth |
|---|---|---|---|
| `propose` | 25 | a good action is among the candidates (recall), also scored on the model's own list before PokeChamp adds HeuristicBot's pick | actions within 10 points of the best Showdown playout win rate; kept only where the best beats the median action by 15 points and at most 3 actions are good |
| `predict` | 30 | the opponent's actual move is among the predicted replies | what a SearchBot opponent played in 24 recorded battles |
| `evaluate` | 40 | the score orders two sibling positions the right way; the same position scored twice agrees within 5% of the range | playout win rates: 13 pairs from the leaf diagnostic's saved truth, 27 from recorded decisions (the positions after the best and the worst first action, at least 25 points apart) |
| `legality` | 30 | output parses, every action legal, a reply with no stray lines, a bare number for a score | `state.get_legal_actions()`; 10 forced-switch positions run propose only |
| `known-failures` | 11 | over-switching, ignoring a setup sweeper (#158), chip damage and hazards | hand-built positions, see below |

"Chance" in the report is what a random answer would score on the same case, so a recall of 60% where chance is 57%
means nothing.

### How the ground truth was made

Once, free, on Showdown's simulator (`build_fixtures.py`):

1. `record`: SearchBot against SearchBot, 24 battles, 1,534 decisions, both sides kept with their choices.
2. `truth`: for 90 of our-side decisions, 40 playouts per distinct first action, both sides then played by
   `HeuristicBot`, the opponent's first reply also `HeuristicBot`'s, unrevealed opponent Pokemon filled with
   stand-ins from other battles. Win rate counts a draw as half and leaves unresolved playouts out.
3. `assemble`: picks the cases and writes the two fixture files. `fixtures/playouts.json` keeps every action's win rate.

Weaknesses of this truth, not fixed:

* Playouts use `HeuristicBot` for both sides, so they favour plain damage and rarely credit setup or status moves. The
  propose cases are the best action *under that policy*. All 10 propose misses by the no-LLM baseline have a
  switch, `rest`, `auroraveil` or `thunderwave` as the good action, which hints at this.
* 40 playouts per action is noisy (a win rate is about 8 points off). The decisiveness filter drops 65 of 90 positions
  to keep the survivors meaningful, which also means the kept cases are the ones where the heuristic bot's playout
  has a strong opinion.
* Predict keeps only turns where the opponent's real move is one the opponent's view lists. 209 recorded turns
  were dropped for that reason, mostly because SearchBot played a move not yet revealed and not in the sampled set. No
  role could name it, but it means the predict cases skew toward revealed moves and switches.
* The evaluate pairs from recorded decisions compare single simulated leaves, so one roll can separate a pair.
* The tool pick: PokeChamp adds `HeuristicBot`'s choice to a model's proposed and predicted lists. The "as shipped"
  rows include it; the "model's own list" rows do not. Read the second one when asking whether the model helps.

### Known failures, and where I am unsure

`eval_known_failures.py` builds each position and `validate()` checks the claim with the damage calculator (who KOs,
who is faster, how much a hit takes). Opponent teams are fully revealed and Terastallization is off, so Tera behaviour is
not covered. The playout cross-check (`playout_check` in `ground_truth.json`) is saturated: every action wins 89 to 100% of 40 playouts because each team is the whole of its side and ours is stronger, so it neither supports nor contradicts the answers. They rest on the calculator and my judgement. The right answers are mine; overrule them in `eval_known_failures.py` and rerun `build_fixtures.py assemble`.

| case | right answer | confidence |
|---|---|---|
| `kf-overswitch-ko` | attack with Earthquake: faster and KOs | high |
| `kf-overswitch-favourable` | Crunch: Psychic cannot hurt Tyranitar, Crunch is super effective | high |
| `kf-setup-free` | Dragon Dance: the opponent's best hit is 23%, DD lifts the best attack from 33% to 49% | medium. Attacking now is also defensible |
| `kf-setup-done` | Outrage or Earthquake: at +2/+2 and both KO | high |
| `kf-chip-wall` | Toxic: Moonblast does 10% a hit against a Blissey that heals 50% | medium |
| `kf-eval-sweeper-*` (3) | a +2 or +4 sweeper position scores lower for us than the same position at +0 | high |
| `kf-eval-hazards`, `-toxic`, `-opp-chip` | hazards on our side, our active badly poisoned, or their active badly poisoned shift the score the right way | high |

Not covered: stall teams as a whole (one wall position only) and over-switching from a bad matchup (the case where
switching is right). Terastallization is in the `tera` tag below. Arena losses come in through `replays_to_fixtures.py`.

## Replay cases and Tera cases

Two more tags, kept apart so the numbers above stay comparable to the committed baselines. Their positions are in
`fixtures/replay_fixtures.pkl` and `fixtures/replay_truth.json` (written by `replays_to_fixtures.py`) and, for the
hand-built Tera cases, in `eval_tera_cases.py` (no pickle: they are built on load).

| tag | cases | what is checked | ground truth |
|---|---|---|---|
| `replays` / predict | 36 | the opponent's actual move is among the predicted replies | what the opponent played in a lost battle's replay |
| `replays` / loss turn | 23 | the first candidate is not the action the losing bot played (`unreviewed`) | the turn where our side lost the most material more than the opponent did |
| `tera` / propose | 3 | the first candidate is the agreed move and Terastallizes or not as agreed | hand-built, checked with the damage calculator: Tera to survive, Tera to KO, hold Tera |
| `tera` / predict | 18 | the opponent's move, with its Tera choice, is among the predicted replies | 8 turns the opponent Terastallized, 10 the first turn it could have and did not |

### Turning a loss into cases

```bash
export SHOWDOWN_DIR=.showdown LANGFUSE_HOST=
PYTHONPATH=$PWD python tests/evals/replays_to_fixtures.py DIR_OR_FILE... --player Arceus [--append] [--copy-sources]
```

It takes replay HTML (what `arena.serve --replays` and `arena.replay.render_replay_html` write, and what Showdown's
"Download replay" button gives) or a raw protocol log. `--player` is a substring of our bot's name, and only battles
that bot lost are used; leave it out and the loser of every replay is "us". `--dry-run` lists the losses and stops.
Use `--append` to add to the saved cases instead of replacing them. It runs one Node process for the simulator's
set sampler and no model.

What the converter rebuilds, and what it guesses (`replay_fixtures.py` has the full list): our team is every Pokémon of
ours that appears in the replay, with the moves, item and Tera type seen by the end; moves it never used are
filled from sampled random-battle sets and marked `sampled`; stats come from base stats and the Random Battle spread,
and HP from the percentage in the log. A Pokémon that never came in is missing, so our bench can be shorter than it
was. The opponent's information is only what had been shown by the start of that turn.

A loss-turn case is a candidate, not a verdict. The turn is picked by a rule (our material lost minus theirs, at
least 0.4, the top two per loss), and nobody has checked that another action was better. The test passes when the
first candidate differs from what was played, and the report prints that row with `unreviewed` in its name and the
chance of passing. To promote a case, read the replay, then set `right` in `replay_truth.json` to a list of action keys
(`["move:earthquake"]`). It is then scored as "the first candidate is one of these", in its own row.

### What is checked in, and what is missing

* The 12 replays under `fixtures/sample_games/` are cross-eval replays (`results/cross-eval-2026-12-08/replays`), which are
  real Showdown battles on a local server in which `ArceusCPU` lost, mostly to `SearchBot`, `HeuristicBot`,
  `MaxPowerBot` and `RandomBot`. They are not Arena games. The Arena's replays are written on the Lightsail server and
  none is on this machine, so no case comes from an outside bot's win. When some are copied here, run the command
  above with `--player Arceus` (or whichever hosted bot lost) and `--append`.
* ydsouzaBot: no replay, log or result for it is in the repo. The only trace is the setup-sweeper write-up
  (`results/setup-sweeper-eval-2026-11-27/README.md`), which describes its style (setup moves plus Tera) without its
  games. The `kf-setup-*` and `kf-eval-sweeper-*` known-failure cases are the closest stand-in. When its replays exist,
  `--player ydsouzaBot` builds the cases, and the loss turns where it set up and swept are the ones to review.
* The opponent's view the search builds never offers Terastallization to the opponent (`can_terastallize` is False), so
  the shipped search cannot predict a Tera. The `tera` predict positions turn it on to test whether a role can, so
  the row measures the role, not the current search.
* The Tera calculator drops the original types' STAB after a Tera and Showdown keeps it, so `tera-ko` and `tera-survive`
  were built to be right under either rule. `tera-hold` is medium confidence: a Tera on a KO also wins that turn.

## Files

| file | role |
|---|---|
| `conftest.py` | options, markers, backend and recorder fixtures, the report at the end of a run |
| `eval_backends.py` | `HeuristicBackend`, `LLMBackend` (over a counting wrapper), `make_backend` and the spend guard |
| `eval_metrics.py` | Wilson interval, chance rates, the custom assertions |
| `eval_report.py` | per-tag table with efficiency; `python tests/evals/eval_report.py compare base.json other.json` |
| `eval_recorder.py`, `eval_fixtures.py` | outcome records; fixture loading and the call-count estimate |
| `eval_known_failures.py` | the hand-built positions and their validation |
| `build_fixtures.py` | builds the fixtures (`record`, `truth`, `assemble`); a normal run never calls it |
| `replay_fixtures.py`, `replays_to_fixtures.py` | the replay parser and the script that turns replays (Arena losses) into cases |
| `eval_tera_cases.py` | the hand-built Tera positions and `validate()` |
| `test_eval_replays.py`, `test_eval_tera.py` | the `replays` and `tera` checks; `test_eval_replay_fixtures.py` always runs |
| `test_eval_<tag>.py` | one file per tag; `test_eval_harness.py` always runs |

If a change to `BattleState` makes `fixtures.pkl` stale, `test_eval_harness.py` fails; rebuild with `build_fixtures.py`.

## Codex as the model

`--eval-backend llm:codex/<model>` runs each call through the local Codex CLI (`codex exec`, read-only, in an empty folder). It needs no key and has no per-call bill. Set `ARENA_LLM_DAILY_TOKENS=0`, since Codex adds about 18,000 tokens of its own instructions to each call. The first run is in `results/pokechamp-evals-2026-12-06-codex/`.

`eval_report.py` needs the repo on the import path: `PYTHONPATH=$PWD python tests/evals/eval_report.py compare A/summary.json B/summary.json`.

## Porimon backends

`--eval-backend porimon:<provider>/<model>` (calculator report in the prompt) and `porimon-tools:<provider>/<model>` (the model calls the calculator) run `agents/porimon` as one action pick per position. Only `propose`, `legality` and the propose known failures apply; predict and evaluate are skipped. `propose/recall (first candidate only)` scores a single pick and is the row to compare across agents. Memory is empty in these runs. See `results/porimon-2026-12-07/`.
