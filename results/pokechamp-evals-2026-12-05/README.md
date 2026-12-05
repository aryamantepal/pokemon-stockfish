# Decision-level eval suite: no-LLM baseline (2026-12-05)

First baseline for the suite in `tests/evals` (#159). No model was called: the backend is `heuristic`, which ranks
actions by one turn of lookahead on Showdown's simulator scored by `SearchBot.evaluate_state`, and scores positions
with `evaluate_state` itself. It validates the suite end to end and sets the floor an LLM role has to beat.

Prediction before running: the heuristic would beat chance on predict and on the ordering of siblings, and do worse
than chance on propose, because the propose truth comes from HeuristicBot playouts, which the lookahead does not copy.
Result: right on predict (97% against 58% chance), about even on ordering (65% against 50%), and propose came out at
chance (60% against 57%).

Command (from the repo root, commit `fed2578` plus this branch):

```bash
export SHOWDOWN_DIR=.showdown LANGFUSE_HOST=
PYTHONPATH=$PWD pytest tests/evals --run-evals --eval-backend heuristic --eval-out results/pokechamp-evals-2026-12-05
```

Cost: $0. 158 tests pass in about 25 s. Files: `report.md` (the tables), `summary.json`, `cases.jsonl` (every case, with message).

## Results

See `report.md`. Pass rate per check, with the 95% Wilson interval and what chance would score:

| check | pass | rate | interval | chance |
|---|---|---|---|---|
| propose recall (as shipped) | 15/25 | 60% | 41% to 77% | 57% |
| predict recall | 29/30 | 97% | 83% to 99% | 58% |
| evaluate within-pair order | 26/40 | 65% | 50% to 78% | 50% |
| evaluate repeat noise | 40/40 | 100% | 91% to 100% | - |
| legality (propose / predict / evaluate) | 30/30, 19/19, 19/19 | 100% | 83% to 100% | - |
| known failures, propose | 4/5 | | | |
| known failures, evaluate | 6/6 | | | |

The known-failure propose miss is `kf-chip-wall`: the lookahead's first candidate is a switch, not Toxic.

Efficiency: 0 model calls and 0 tokens by construction. Latency per case is about 0.2 s for propose and predict (the
lookahead, 4 samples per pair) and under a millisecond for evaluate. An LLM role replaces that with one call per case
for propose and predict and one per score for evaluate, so the comparison to make is calls, tokens and seconds per
*correct* case against these rows (`python tests/evals/eval_report.py compare <this>/summary.json <other>/summary.json`).

## What this says, and does not

* The suite ran from fixtures with no model and produced a full report, so the plumbing works. Legality is 100% for the
  baseline; the interesting legality numbers will be the model's.
* The weakest role for the baseline is `propose`, and it is at chance on these cases. That says little about an LLM:
  the truth is the best action under HeuristicBot playouts, which favours switches and recovery moves the lookahead does
  not choose. Do not read a model's propose recall as "better than the baseline" without also reading the chance column.
* `evaluate` ordering at 65% (interval 50% to 78%) is consistent with the leaf diagnostic's weak positive correlation
  and cannot tell 65% from 50%. 40 pairs is small. More pairs need more playouts, which are free.
* The 11 known-failure cases have 3 to 6 cases per weakness; treat them as a regression list, not a rate.
* The free or local model run the issue asks for is not done: no local model is installed here and I did not call any
  provider. See `tests/evals/README.md` for the command.
