# PokeChamp tiebreak: heuristic search, LLM only for near-ties (2026-11-21)

Hypothesis (battle results are at the end of this file): the leaf diagnostic (`../pokechamp-leaf-diagnostic-2026-11-20/README.md`) found that model scores rank positions across battles but are noise within a pair, while the heuristic is consistent within a pair. So keep the heuristic for every decision and ask the LLM only where the heuristic has no preference. `agents/pokechamp_nollm` (N=8, lambda 1.0) beats Mewtwo 57/100. The calibration and stub trials call no model; the Haiku run at the end is paid.

## The agent (`agents/pokechamp_tiebreak/agent.py`)

Same search as `pokechamp_nollm` (default N=8, lambda 1.0 when the env vars are unset). After it values each root action, the actions within `POKECHAMP_TIE_MARGIN` (default 0.05, heuristic units) of the best form the tie set, at most `POKECHAMP_TIE_MAX` (3), best first. With two or more, the LLM breaks the tie:

- Each candidate's position is the first unfinished sim of (that action, the reply that gave it its worst value). `search.py` exposes these through three new `DecisionTrace` fields set by the root `_action_values`; nothing else in the search changed.
- Each position is scored with `prompts.evaluate_prompt` and `POKECHAMP_TIE_CALLS` (2) calls averaged, all in parallel. The highest mean wins; an equal mean keeps the heuristic's order.
- A call that errors, times out, or returns no number, a spent budget, or a candidate with no unfinished sim sends the decision to the heuristic's best and counts the reason. A best value that is a won or lost battle (|value| >= 500) is not a tie.
- Haiku 5.5 runs with thinking off (`{"thinking": {"type": "disabled"}}`, the default extra body for that model), `max_tokens` 32, 10 s call timeout.

Logs: `tiebreak-decisions.jsonl` in `ARENA_LLM_LOG_DIR`, one line per searched decision (best value, gap, tie, candidates with values, reply, LLM scores and mean, pick, whether it changed, fallback reason). Each battle's result line carries `tb_decisions`, `tb_ties`, `tb_scored`, `tb_changed`, `tb_fallbacks`, `tb_fallback_reasons`, plus the usual `llm_calls`, `llm_*_tokens`, `llm_cost_usd`.

## Margin (`calibration/`, free)

16 battles of the tiebreak agent against Mewtwo with the stub LLM and margin -1 (never ties), so it plays the heuristic's pick and logs every decision's gap between the best and second-best root action. 552 decisions with two or more legal actions.

| margin | tiebreak rate | | margin | tiebreak rate |
|---|---|---|---|---|
| 0.00 | 15.6% | | 0.08 | 34.8% |
| 0.02 | 21.4% | | 0.10 | 40.6% |
| 0.03 | 24.5% | | 0.20 | 58.5% |
| 0.04 | 26.1% | | 0.50 | 81.2% |
| **0.05** | **28.3%** | | 1.00 | 92.6% |
| 0.06 | 31.7% | | | |

15.6% of decisions tie exactly (gap 0); 3.3% have a best value of +-1000 (a sure KO or loss) and are skipped. Gap percentiles over non-terminal decisions: p25 0.029, p50 0.147, p75 0.346, p90 0.626. The default is 0.05, which lands on 28% of decisions.

## Stub-LLM trial (`fake-trial/`, free)

6 battles against Mewtwo, margin 0.05, an LLM that answers a random 1-100. It confirms the agent plays, logs and counts. It says nothing about strength.

| | |
|---|---|
| decisions searched | 197 (32.8 per battle) |
| tiebreaks | 52 (26.4%, 8.7 per battle), 0 fallbacks, 0 exceptions, 0 timeouts |
| pick changed | 26 of 52 (50%; random scores, so this is the floor of a coin flip, not an estimate for a real model) |
| LLM calls | 246 (41 per battle, 4.7 per tiebreak) |
| max decision latency | 517 ms (the search; the stub is instant) |

## Paid projection

Haiku 5.5 at $0.10 / $0.50 per million tokens. The diagnostic measured 943 input and 15 output tokens a call, so one call is $0.000102 (checked through `LLMClient` with a stub transport).

| | calls per battle | cost per battle | 50 battles |
|---|---|---|---|
| from the stub trial (26% tiebreaks) | 41 | $0.0042 | $0.21 |
| at 28% tiebreaks (the calibration rate) | about 44 | about $0.0045 | about $0.23 |
| ceiling: 3 candidates x 2 calls on every tie, 40 decisions | 6 x 0.28 x 40 = 67 | $0.0069 | $0.34 |

A real model's latency adds about 0.6 s a tiebreak (the diagnostic's Haiku mean was 0.64 s, max 2.1 s), well inside the 60 s clock.

## Run

```bash
nohup caffeinate -is results/pokechamp-tiebreak-2026-11-21/launch.sh 50 1.00 > results/pokechamp-tiebreak-2026-11-21/launch.log 2>&1 &
```

`launch.sh <matches> <usd cap> [margin]` starts `run.sh tiebreak` and `run.sh control` together (the control is `pokechamp_nollm`, same N, lambda, clock and opponent, $0), then `watchdog.py` on the tiebreak run. Both play `v1-search` in `gen9randombattle` on the local Showdown server with `--timeout 60`. The tiebreak run's spend is capped twice: `POKECHAMP_TOTAL_USD` (a `DailyBudget` pinned to the start day, past which every decision is the heuristic's and is counted as a `budget` fallback) and the watchdog, which stops the run at cap minus $0.02. The cap is far above the projection; a real number is about $0.25.

Report from `tiebreak.jsonl` and `control.jsonl` (wins, `tb_*` sums, `llm_cost_usd` per battle) and `llm-tiebreak/tiebreak-decisions.jsonl` (what the LLM changed). 50 battles against 57/100 cannot separate a few points: run more battles or read the pick-change rate and fallback count before a win rate.

## Results (2026-11-21, 100 battles each, run side by side against Mewtwo)

| agent | wins vs Mewtwo | 95% Wilson | mean / max decision | timeouts, exceptions, unplayed |
|---|---|---|---|---|
| tiebreak (Haiku on near-ties, margin 0.05) | 44/100 | 35–54% | 474 ms / 1,608 ms | 0 |
| control (`pokechamp_nollm`, N=8, λ=1.0) | 41/100 | 32–51% | 282 ms / 644 ms | 0 |

- **Ties:** 990 of 3,397 searched decisions went to Haiku (29%). It scored 972 of them and changed the heuristic's pick in 474 (49% of those scored).
- **Fallbacks:** 18, all replies with no number (Haiku reasoned in prose).
- **Haiku use:** 4,750 calls, $0.43 in all, $0.0043 a battle.
- **The tiebreak and control can't be told apart.** Haiku changed the pick in about 14% of all decisions, and the win rate moved 3 points, well inside the intervals.
- **The control did worse than in phase 1.** It won 41/100, against 57/100 for the same config in `results/pokechamp-search-2026-11-20/` (47–66%). The two intervals barely overlap. Phase 1 ran four runs at once, this run two. Showdown can't seed Random Battles, so the teams differ between runs. Why the rate moved is not known. The N=8 run in `results/pokechamp-samples16-2026-11-21/` (150 battles, same night) gives a third measurement.
