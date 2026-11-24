# Phase 0: the long clock without an LLM (2026-11-24, $0)

Phase 0 of the LLM League plan (#43) asks whether the long clock alone, with no LLM, makes the search stronger. `pokechamp_nollm` (heuristic roles, λ = 1.0, 8 sims per pair, depth 2, top 2 actions and replies) played Mewtwo (`v1-search`), `gen9randombattle`, local Showdown, 60 s clock. The two runs started together (`launch.sh`, 02:31 on 2026-11-24). Showdown can't seed Random Battles, so the runs had different teams.

| sims per pair at turn 2 | wins vs Mewtwo | 95% Wilson | mean / max decision |
|---|---|---|---|
| 2 | 104/200, 52% | 45–59% | 788 ms / 2,182 ms |
| 4 | 87/159, 55% | 47–62% | 2,285 ms / 6,627 ms |

- **4 sims against 2:** within noise (z = 0.51, p = 0.61). Three times the time per decision bought no measured gain.
- **The 4-sim run stopped at 159 of 200.** The maintainer had to leave, so it was stopped by hand. The 159 finished battles are all counted.
- **Exclusions:** none. There were no timeouts, random moves, exceptions or unplayed battles.
- **Mewtwo's fast-sim fallback:** 32 decisions against the 4-sim run, which is about 1 in 150 of Mewtwo's decisions. There were 0 against the 2-sim run. Hypothesis: the 4-sim run's slower decisions left Mewtwo's lookahead process short of CPU. The effect is small, and if anything it favours the 4-sim run.
- **Depth 2 with 2 sims, all runs pooled:** 273/510, 54% (49–58%):
  - this run: 104/200;
  - `../pokechamp-depth2-2026-11-21/`: 169/310.
  - Depth 1 pooled over its two runs: 161/350, 46% (41–51%).
- **Top 3 with 4 sims** took about 5 s a decision, which would have been about 13 hours for 200 battles. It was stopped after 1 battle (`stopped/`).

What this says for the plan: more sims at turn 2 don't buy a measurable gain, so depth 2 with top 2 and 2 sims stays the base for phase 1. It already sits well inside the long clock.
