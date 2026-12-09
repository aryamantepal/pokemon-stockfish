# Replay and Tera cases: no-LLM baseline (2026-12-09)

First run of the `replays` and `tera` tags added to the eval suite (#159). No model was called and nothing was spent:
the backend is `heuristic`, the same one-turn lookahead as `results/pokechamp-evals-2026-12-05/`.

```bash
export SHOWDOWN_DIR=.showdown LANGFUSE_HOST=
PYTHONPATH=$PWD pytest tests/evals --run-evals --eval-backend heuristic --eval-tag replays --eval-tag tera \
  --eval-out results/pokechamp-evals-2026-12-09-replays-tera
```

80 cases, 14 s, one process. Files: `report.md`, `summary.json`, `cases.jsonl`.

| check | pass | rate | interval | chance |
|---|---|---|---|---|
| replays / predict recall | 34/36 | 94% | 82% to 98% | 61% |
| replays / loss turn: first candidate is not the played action (unreviewed) | 16/23 | 70% | 49% to 84% | 86% |
| tera / predict: opponent Terastallizes | 6/8 | 75% | 41% to 93% | - |
| tera / predict: opponent holds Tera | 4/10 | 40% | 17% to 69% | - |
| tera / propose (3 hand-built) | 2/3 | | | - |

How to read it:

* Predict recall (94%) matches the recorded-battle baseline (97%): the lookahead names a move or switch the opponent
  really played. The cases come from `ArceusCPU` losses against bots that play plain moves.
* The loss-turn row is below chance, which says little. The losing bot is `ArceusCPU`, which runs the same kind of
  lookahead, so the baseline often picks what it picked (7 of 23). These cases are unreviewed: see
  `tests/evals/README.md` before reading anything into the row.
* The Tera predict rows are the baseline's one best reply per move, with or without Tera. They split near an even coin
  because the baseline keeps one variant of each move and the choice between them is not what it ranks well. A model
  that tags every reply with Tera would pass the first row and fail the second, which is why both rows exist.
* Hand-built Tera: Tera to survive and Tera to KO pass, holding Tera fails (the baseline spends it on a plain KO). Three
  cases show nothing about a rate.

Sources: 12 lost `ArceusCPU` battles from `results/cross-eval-2026-12-08/replays`, copied to
`tests/evals/fixtures/sample_games/`. They are local Showdown battles, not Arena games; see the README there for what
is missing.
