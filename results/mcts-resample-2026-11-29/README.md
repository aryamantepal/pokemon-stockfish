# Does resampling the opponent's hidden set help MCTS? (2026-11-29, $0)

## Question

`agents/mcts_nollm` (#160) draws the opponent's unrevealed moves, item, ability and Tera type from Showdown's random-battle sets once per decision, as Arceus does. Does drawing a fresh set every iteration (`MCTS_RESAMPLE=iteration`, determinized search) make it beat Arceus? Arceus cannot do this, so it is the one thing MCTS could use that Arceus cannot.

## Prediction (written before any A/B run)

- Resample against Arceus (10 s clock, 8,000 ms budget): **50%**, inside 42% to 58%. #160's `decision` mode got 48.0% (41% to 55%) in the same setup.
- Resample minus decision, both against Arceus on the same machine at the same time: **+2 points**, with an interval about 14 points to each side. I expect no measurable difference, and put under 10% on an interval that excludes 0 on the positive side.
- Resample at 400 ms against Mewtwo (500 ms clock): **52%**, inside 42% to 62%. Same as #160 (52.5%).
- Iteration cost: a draw per iteration is one more round trip to the Node process. A 1 s probe against `v0-heuristic` (6 battles each) gave 384 against 472 median iterations per decision, about 20% fewer. Resampling spends that on diversity, and I expect the loss and the gain to roughly cancel.
- Why a small effect: a random-battle Pokémon has 4 moves and the opponent has usually shown 1 or 2 of them by the middle of the battle, and the search evaluates moves it has not seen with the same engine in both modes. The draw changes which hidden moves exist, not what we can do about them.

## Answer

No. Drawing a fresh set every iteration won 112 of 199 against Arceus (56.3%), and drawing once per decision, in the same runs at the same time, won 122 of 198 (61.6%). Resample minus decision: **-5.3 points (Newcombe 95% -14.8 to +4.3, p = 0.28)**. That is no measured difference, with the point estimate on the wrong side, and decision mode was ahead in each of the three parts. At 400 ms against Mewtwo, resample won 116 of 200 (58.0%). `MCTS_RESAMPLE` stays `decision` by default.

## Method

- The code: `agents/mcts_nollm/search.py`, "Resampling" in the module docstring. At the root, each iteration draws the opponent's hidden set with `opponent_view`, the replies are keyed by action, each reply is counted as available when the draw holds it, and UCB uses `ln(availability)` for the opponent's side (single-observer ISMCTS). Below the root the tree is as before. Tests: 12 new in `tests/test_mcts_nollm.py` (a legal action, still finds a KO, one draw per iteration against one per decision, fresh draws per seed and iteration, replies from later draws join the root, availability counts, a reply the draw lacks is never picked, no `sample_sets` keeps one draw, a forced switch at the root keeps one draw, budget and no LLM, determinism, the env setting).
- Head to head: `ARCEUS_SIM_WORKERS=1 MCTS_RESAMPLE=<mode> MCTS_BUDGET_MS=8000 python -m arena.run --challenger agents/mcts_nollm/agent.py --benchmark v2-pokechamp --engine local --workers 4 --timeout 10 --matches N`. MCTS is the challenger, so wins are MCTS wins. The screen ran resample alone (100 battles). The confirm tier ran both modes at the same time, so load hit both: parts a and b were stopped by the pause on 2026-11-30, and part c topped each arm up to 200 with fresh random seeds (`run_rest.sh`). 3 battles in part c went past the runner's 600 s limit and were dropped (1 resample, 2 decision), so the arms have 199 and 198.
- CPU League check: `MCTS_RESAMPLE=iteration MCTS_BUDGET_MS=400 ... --benchmark v1-search --workers 3 --timeout 0.5 --matches 200`, the same as #160's CPU run except the mode.
- Statistics: Wilson 95% intervals, Newcombe 95% interval for the difference, two-sided two-proportion z-test (`arena.stats`). `python results/mcts-resample-2026-11-29/summarize.py DIR[,DIR...]` and `... --diff A B` print them.

## Results

| run | wins | win rate (Wilson 95%) | MCTS timeouts | Arceus/Mewtwo timeouts | median iterations per decision (25th to 75th percentile) | load average, mean (max) |
|---|---|---|---|---|---|---|
| screen, resample vs Arceus | 62/99 | 62.6% (52.8% to 71.5%) | 0 | 0 | 4,820 (3,764 to 5,933) | 8.6 (18.3) |
| **confirm, resample vs Arceus** | **112/199** | **56.3% (49.3% to 63.0%)** | 0 | 8 in 7 battles | 2,193 | 33.6 (111.3) |
| **confirm, decision vs Arceus** | **122/198** | **61.6% (54.7% to 68.1%)** | 1 | 9 in 6 battles | 3,018 | same runs |
| CPU League, resample vs Mewtwo, 500 ms | 116/200 | 58.0% (51.1% to 64.6%) | 0 | 0 | 192 (166 to 225) | 7.6 (9.3) |

Confirm tier by part (both arms at the same time in each):

| part | resample | decision | median iterations, resample / decision | load average, mean (max) |
|---|---|---|---|---|
| a | 57/98 (58.2%) | 56/90 (62.2%) | 2,444 / 3,287 | 37.8 (93.1) |
| b | 20/38 (52.6%) | 24/37 (64.9%) | 1,656 / 2,094 | 51.0 (111.3) |
| c | 35/63 (55.6%) | 42/71 (59.2%) | 2,091 / 3,042 | 19.5 (45.6) |

No battle was unplayed, no agent raised, and MCTS never fell back to the fast sim. Without the battles in which Arceus missed its clock (a random move for Arceus helps MCTS), resample won 110 of 193 (57.0%) and decision 119 of 195 (61.0%): -4.0 points (-13.7 to +5.7), the same reading.

## Prediction against the outcome

- Resample against Arceus, predicted 50% inside 42% to 58%: **56.3%**, inside.
- Resample minus decision, predicted +2 with about 14 points to each side, no measurable difference: **-5.3 (-14.8 to +4.3)**, no measurable difference, inside the predicted spread, on the other side of 0 from the guess.
- Resample at 400 ms against Mewtwo, predicted 52% inside 42% to 62%: **58.0%**, inside. #160's decision mode got 52.5% (105/200) in the same setup, but not at the same time, so this is not a comparison of the modes.
- Iteration cost, predicted about 20% fewer: **27% fewer** in the confirm tier (median 2,193 against 3,018), and 23% fewer at 400 ms (192 against #160's 249). Each draw is a round trip to the Node process. The prediction that diversity would make up for it did not hold: decision mode was ahead in every part.

## Confounds

- **Load.** Other sessions kept the machine busy through parts a and b (load average up to 111). MCTS's search is bounded by time, so load cuts its iterations, and resample's extra round trip per iteration costs more when the machine is busy. The two arms ran at the same time, so the comparison is fair to the machine, but it is a comparison at about 2,000 to 3,000 iterations, not at the 4,800 the screen got on a quieter machine.
- **Decision mode is stronger here than in #160** (61.6% against 48.0% vs Arceus). This run's decision arm had a median of 3,018 iterations to #160's 1,165, at lower load. That fits "MCTS gets stronger with more search", but the two were not run side by side, so it is a lead, not a result.
- **Dropped battles.** 3 battles ran past 600 s (very long battles) and are missing, 1 and 2 per arm, as in #160.

## Verdict

Resampling the opponent's hidden set per iteration does not make MCTS beat Arceus, and these runs cannot show that it helps at all: the point estimate is 5 points worse, inside noise. The default stays one draw per decision. The mode is opt-in (`MCTS_RESAMPLE=iteration`) and changes nothing unless set. If decision-mode MCTS is worth pursuing, the lead above is the one to test: an iteration-matched or quiet-machine run of decision-mode MCTS against Arceus.

## Files

- `screen-iteration/`, `confirm-{iteration,decision}-{a,b,c}/`, `cpu-iteration-vs-mewtwo/`: `battles.jsonl` (one line per battle), `decisions.jsonl` (one line per search decision: time, iterations, slowest iteration, root replies), `run.out` (the runner's output) and `load.txt` (1-minute load average once a minute). The two arms of a part share one sampler, so their `load.txt` files are the same.
- `run_rest.sh`: part c and the CPU League check. `summarize.py`: the tables.
