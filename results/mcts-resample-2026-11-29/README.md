# Does resampling the opponent's hidden set help MCTS? (2026-11-29, $0)

## Question

`agents/mcts_nollm` (#160) draws the opponent's unrevealed moves, item, ability and Tera type from Showdown's random-battle sets once per decision, as Arceus does. Does drawing a fresh set every iteration (`MCTS_RESAMPLE=iteration`, determinized search) make it beat Arceus? Arceus cannot do this, so it is the one thing MCTS could use that Arceus cannot.

## Prediction (written before any A/B run)

- Resample against Arceus (10 s clock, 8,000 ms budget): **50%**, inside 42% to 58%. #160's `decision` mode got 48.0% (41% to 55%) in the same setup.
- Resample minus decision, both against Arceus on the same machine at the same time: **+2 points**, with an interval about 14 points to each side. I expect no measurable difference, and put under 10% on an interval that excludes 0 on the positive side.
- Resample at 400 ms against Mewtwo (500 ms clock): **52%**, inside 42% to 62%. Same as #160 (52.5%).
- Iteration cost: a draw per iteration is one more round trip to the Node process. A 1 s probe against `v0-heuristic` (6 battles each) gave 384 against 472 median iterations per decision, about 20% fewer. Resampling spends that on diversity, and I expect the loss and the gain to roughly cancel.
- Why a small effect: a random-battle Pokémon has 4 moves and the opponent has usually shown 1 or 2 of them by the middle of the battle, and the search evaluates moves it has not seen with the same engine in both modes. The draw changes which hidden moves exist, not what we can do about them.
