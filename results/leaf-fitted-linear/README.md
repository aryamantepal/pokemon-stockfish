# Fitted leaf weights: nine terms, logistic regression, no gain (refs #140)

`ArceusFitted` (`agents/arceus_fitted/agent.py`) is Arceus with one change: the leaf score is a weighted sum of nine terms with weights fitted to battle outcomes, instead of SearchBot's hand-tuned sum. The search, the clock and everything else are Arceus's.

## Idea

The value nets (#202, #209) changed the move often and lost. A few weights stay close to the hand-tuned score and cannot overfit the way a net can. `agents/arceus_fitted/features.py` splits `SearchBot.evaluation_components` into nine terms: Pokémon left, their HP, their status cost, active HP (new), stat stages, setup-sweep threat, hazards, KO race, and who is faster (new). With the hand-tuned weights they add back up to `evaluate_state` exactly (`tests/test_arceus_fitted.py`). The weights are in the hand-tuned score's units, so the 1000-point terminal scores and the search's pruning compare as before.

How it differs from the failed attempts: it is a re-weighting of the same terms, not a new state encoding, and it is fitted on leaves as the search scores them. The opponent in a leaf has only its revealed Pokémon, which is the case #202 found the unseen-Pokémon count broke. Even so, how many Pokémon the opponent has shown is the same for every leaf of a decision, so the fit includes it as a free column (`revealed`) that soaks up the difference between decisions. It is never used to score a leaf.

## Data and fit

- Data: ArceusFitted with the hand-tuned score (`ARCEUS_FITTED_WEIGHTS=none`, so it played as Arceus) against Mewtwo, `--seed 217300`, 150 battles (79 wins), stopped early from the planned 400 because the machine was at load 40 to 60. Mewtwo fell back to the fast sim in 33 of the 150 battles. `ARCEUS_FITTED_LOG` wrote each decision's root state, the move played and 60 randomly chosen leaves out of those the search scored (about 400 to 900 per decision). Leaves are labelled with the battle's outcome, and each decision counts once. Per-battle results are in `data-gen.jsonl`; the leaf log (about 130 MB) is not committed.
- Split by battle: 112 battles (3,398 decisions, 225,690 leaves) to fit, 38 (1,039 decisions, 70,714 leaves) held out.
- Fit (`scripts/fit_leaf_weights.py`): logistic regression, no intercept, shrunk toward the hand-tuned weights (times one fitted scale of 0.074 logit per point). Shrinkage strength by 5-fold cross-validation over battles.

## Offline check, held-out battles

`hand` is the hand-tuned score times its scale. `hand+shift` is that with `revealed` as a free term, the baseline for what a between-decision shift alone buys. `fitted` includes `revealed`; `fitted-bot` sets it to its training mean, which is what the agent can use. Intervals are 95% bootstrap over the 38 held-out battles; "vs hand" is the paired difference.

| model | log-loss | vs hand | accuracy | vs hand |
|---|---|---|---|---|
| constant | 0.6931 | +0.0069 (-0.041 to +0.055) | 0.500 | -0.102 (-0.221 to +0.017) |
| hand | 0.6862 (0.639 to 0.735) | | 0.602 | |
| hand+shift | 0.6943 | +0.0081 (-0.012 to +0.028) | 0.556 | -0.046 (-0.114 to +0.024) |
| fitted (strength 1000) | 0.6973 | +0.0111 (-0.007 to +0.028) | 0.550 | -0.052 (-0.125 to +0.022) |
| fitted-bot (strength 1000) | 0.6853 | -0.0009 (-0.020 to +0.017) | 0.578 | -0.024 (-0.088 to +0.044) |

No fitted model beats the hand-tuned score, and none is separable from it. The held-out log-loss of all of them is within 0.01 of the constant 0.693. The outcome is only weakly predictable from these terms, and with labels that are the same for every leaf of a decision, the fit has little to learn the within-decision differences from.

Cross-validation chose the strongest shrinkage on the grid both times. On the grid I set before looking (up to 1000) it chose 1000. Widened to 100,000 it chose 100,000, where every weight is within 1% of hand-tuned and the held-out result is the hand-tuned score again (log-loss +0.0009 and -0.0004 against hand, accuracy +0.001 and +0.003; `report-cv-wide.json`). The deployed weights are the strength-1000 fit, so the battle arm tests a genuinely different score rather than a copy of the hand-tuned one.

Deployed weights (`agents/arceus_fitted/weights.json`), hand-tuned in brackets: alive 1.43 (1), HP 0.98 (1), status 0.64 (1), active HP 0.06 (0), stat stages 1.07 (1), sweep 1.33 (1), hazards 0.52 (1), KO race 1.42 (0.3), faster -0.01 (0).

### How often it changes the move

300 held-out decisions replayed on Showdown's simulator (`scripts/replay_leaf_weights.py`):

| comparison | decisions with a different action |
|---|---|
| fitted weights vs hand-tuned, same simulator seed | 88 (29.3%) |
| hand-tuned vs hand-tuned, simulator seed 42 vs 43 | 92 (30.7%) |
| fitted weights vs hand-tuned, other seed | 102 (34.0%) |

Re-rolling the hand-tuned search alone changes the move as often as the fitted weights do. The fitted weights' effect on the move is not distinguishable from the search's own sampling noise.

## Battle arm

`arena.run --challenger agents/arceus_fitted/agent.py --benchmark v1-search --engine local --seed 216600 --timeout 10 --workers 2 --matches 500`, against the shared control (plain Arceus, same flags and seed). Bar, set before the run: at least +3 points with McNemar p < 0.05.

| arm | wins | rate (Wilson 95%) |
|---|---|---|
| ArceusFitted | 247/500 | 49.4% (45.0 to 53.8) |
| Arceus (control) | 253/500 | 50.6% (46.2 to 55.0) |

- Paired gap: -1.2 points (-6.5 to +4.1). Discordant battles: 89 won only by ArceusFitted, 95 only by Arceus. McNemar p = 0.71.
- Without seeds where either Mewtwo fell back in either arm (n = 322): -0.6 points (-7.2 to +5.9), 57 against 59, p = 0.93. Neither Arceus arm had a fallback.
- Mewtwo's fallbacks: treatment arm 208 decisions in 73 battles (too_slow 190, no_known_opponent 18); control 341 decisions in 121 battles (too_slow 319, no_known_opponent 22). Mewtwo's fast-sim fallback is a load effect (its 0.3 s round cap), and the control ran at a different load than my arm.
- Timeouts, random moves and agent exceptions: 0 in both arms. Arceus-side fallbacks: 0 in both.
- Decision latency: mean 637 ms (treatment) and 750 ms (control); worst single decision 5.3 s and 4.4 s, both under the 10 s clock.
- Load average (1 minute, sampled each minute): treatment arm mean 41.8, max 91.7 over 91 samples; control arm mean 49.9, max 96.2 over 112 samples, on 10 cores. Two other experiments, and the data-generation and replay runs of this one, shared the machine, so both arms ran heavily oversubscribed.

## Verdict

**Fail.** The paired gap is -1.2 points with p = 0.71, against a bar of +3 with p < 0.05. Offline, the fitted weights do not beat the hand-tuned score on held-out battles, and cross-validation prefers to stay at the hand-tuned weights. Replaying decisions shows the fitted weights change Arceus's move no more often than a second run of the search does. With the 500-battle interval (-6.5 to +4.1), a gain of +4 points or more is unlikely but this arm cannot rule out smaller effects in either direction.

Why I think it found nothing: the hand-tuned weights are already close to what these nine terms can say about the outcome, and the label (who won the battle) carries almost no information about how the leaves within one decision should rank, which is all the search uses. A fit that did better would need labels that vary within a decision (rollouts from the leaf) rather than the battle result.

## Files

- The battle arm ran at the commit in `commit.txt`. The only later change to the agent is type annotations in `features.py` and `agent.py` (for the repo's mypy ratchet). The leaf score is unchanged, and `tests/test_arceus_fitted.py` checks it against `evaluate_state`.
- Agent: `agents/arceus_fitted/{agent,features}.py`, `weights.json`. Off switches: `ARCEUS_FITTED_WEIGHTS=none` (plain Arceus) and no `ARCEUS_FITTED_LOG` (no logging).
- Scripts: `scripts/fit_leaf_weights.py`, `scripts/replay_leaf_weights.py`, `summarize.py` here.
- Results: `report.json` (deployed fit), `report-cv-wide.json`, `fit.txt`, `replay.json`, `data-gen.jsonl`, `treatment.jsonl`, `control.jsonl` (copied from the coordinator's run, `control-commit.txt`, `control-load-samples.txt`, `control.out`), `treatment.out`, `load-samples.txt`, `commit.txt`, `summary.json`, `paired.out`.
