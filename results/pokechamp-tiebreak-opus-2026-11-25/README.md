# Opus 5.5 breaking near-ties in the no-LLM search (2026-11-25, $3.41)

The tiebreak agent (`agents/pokechamp_tiebreak`, `../pokechamp-tiebreak-2026-11-21/` for the design) with `claude-opus-5-5` instead of Haiku: depth 1, N = 8, λ = 1.0. When root actions are within 0.05 of the best, Opus scores the position each leads to (2 calls each, averaged) and the highest wins. Low effort, a JSON schema for the score, `max_tokens` 1024 (`POKECHAMP_TIE_MAX_TOKENS`, new). Both runs played Mewtwo (`v1-search`), `gen9randombattle`, local Showdown, 60 s clock. `launch.sh 40 3.40` started the tiebreak run, the no-LLM control and the watchdog.

Why Opus: in the offline leaf diagnostic it had the lowest repeat noise of any model, 2.2 points, against a median 2.9-point gap between a decision's best two pairs (`../pokechamp-leaf-diagnostic-2026-11-20/analysis.md`).

| run | battles | wins | 95% Wilson | mean decision |
|---|---|---|---|---|
| Opus tiebreak | 17 | 9 (53%) | 31–74% | 992 ms |
| control, its first 17 battles (side by side with the tiebreak run) | 17 | 5 (29%) | 13–53% | |
| control, all 40 | 40 | 14 (35%) | 22–50% | 429 ms |

- **The watchdog stopped the tiebreak run at $3.41** after 17 battles. The battle in progress was cut off and isn't counted. The control finished its 40.
- **Ties:** 146 of 592 searched decisions (25%) went to Opus. It scored all 146 and changed the heuristic's pick in 87 (60%). 0 fallbacks.
- **Cost:** 672 calls, $0.20 a battle.
- **Too few battles to measure a difference.** The tiebreak run's 53% and the control's 29% over the same stretch overlap (31–74% and 13–53%). The control's 35% over 40 is low for this config, which has measured 41–57% before, so this control drew hard teams or is noise. A 300-battle test would cost about $60.
- **Exclusions:** none. There were no timeouts, random moves, exceptions or unplayed battles.
