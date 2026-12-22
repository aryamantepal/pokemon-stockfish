# Gemini Decision 2 against Jev, 10 battles (2026-12-21)

Ten battles between the two decision models, both with `annotated` options, on seed 2241, `gen9randombattlelongtimer`, local engine, 300 s a decision. Models `gemini-decision-2` and `jev-1.16.0`. New spending is capped at $0.15. The run is for a demo clip, and ten battles can't measure the gap well.

## Prediction, written before the first battle

Gemini wins 7 of 10. Against Alakazam on shared seeds it won 70 of 100 and Jev 44.

## Result

Gemini won 7 of 10 (95% Wilson interval 40% to 89%), as predicted. That is too few battles to show that it beats Jev head to head: the interval includes 50%. The [follow-up](../gemini2-followup-2026-12-21/README.md) plays 100.

There were no fallbacks, illegal choices, API errors, timeouts or random moves on either side. The run cost $0.091 at full prices, $0.062 for Gemini and $0.029 for Jev. `run/summary.json` counts Gemini's decisions only; `run/decisions.jsonl.gz` has both models', told apart by `provider`.
