# MCTS with no LLM against Arceus (2026-11-29, $0)

## Question

Does Monte Carlo tree search, with double progressive widening (DPW) and decoupled UCT at simultaneous-move nodes, beat Arceus's depth-2 pruned minimax at the same clock? Both use the same engine (Showdown's simulator) and the same three roles: every legal action of ours, every reply of theirs, and `SearchBot.evaluate_state` for a leaf. Neither makes an LLM call. Only the search differs.

## Prediction (written before the A/B runs)

- MCTS against Arceus, both on the 10 s clock, MCTS budget 8,000 ms: **48%**, inside 40% to 56%. The likeliest verdict is no measured difference. MCTS runs about 10 times as many engine steps as Arceus, which helps it. Arceus's worst-reply value is a good rule against a heuristic opponent and MCTS's visit count is not, which helps Arceus. I do not know which wins.
- MCTS at 400 ms on the 500 ms CPU League clock against Mewtwo (`v1-search`): **52%**, inside 42% to 62%. Arceus wins 54% against Mewtwo with a 10 s clock. At 400 ms MCTS has a few hundred iterations for 50 to 100 joint actions at the root, so I expect it below Arceus.

Before these runs I played about 70 battles against Mewtwo at 400 ms to find bugs. That run found one (the evaluation sat near +10 for every early position, so a plain tanh squash made all actions look equal; leaf scores are now measured from the root's score) and changed `UCB_C` and `SCORE_SCALE` once. No other tuning was done.

<!-- results:start -->
(results pending)
<!-- results:end -->
