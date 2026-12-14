# Oracle sets: the most opponent-set prediction could win (#198)

`OracleArceus` (`agents/arceus_oracle/agent.py`) is Arceus with the true set (item, ability, Tera type, moves, EVs, IVs, level) of every opponent Pokémon it has seen, handed over by the local runner (`arena.run --engine local --oracle-teams`). Pokémon the opponent has not yet sent out are still guessed as in Arceus, so this measures set prediction only, not team prediction. The hook is local-only and opt-in; the hosted bots and `arena.serve` cannot reach it.

## Method

- OracleArceus v Mewtwo, then Arceus v Mewtwo, on the same 500 seeds: `--engine local --seed 198500 --timeout 10 --workers 2`, one arm after the other (`run.sh`).
- Started 15:44Z, arms switched 16:27Z, ended 17:06Z on 2026-12-14.
- The bar, set before the run: OracleArceus beats Arceus by at least 3 points with McNemar p<0.05.

## Results

| agent v Mewtwo | wins | rate (Wilson 95%) |
|---|---|---|
| OracleArceus | 283/500 | 56.6% (52.2–60.9) |
| Arceus | 257/500 | 51.4% (47.0–55.8) |

- Paired gap: +5.2 points (−0.3 to +10.7). Discordant battles: 111 won only by the oracle, 85 only by Arceus. McNemar p = 0.074.
- Without battles where either side fell back (n=475): +5.3 points (−0.3 to +10.9), 105 to 80, p = 0.077.

Fallbacks per seat:

| arm | OracleArceus / Arceus | Mewtwo |
|---|---|---|
| oracle arm | 0 | 16 decisions in 16 battles (no_known_opponent) |
| plain arm | 0 | 11 decisions in 10 battles (no_known_opponent) |

No timeouts, random moves or agent exceptions in either arm. Mean latency was 259 ms for the oracle and 233 ms for Arceus.

The oracle applied a true set 64,039 times over 16,159 decisions. 425 times it couldn't match a seen Pokémon to the true team because the species changes form in battle (Mimikyu 172, Terapagos 104, Palafin 81, Eiscue 60, Ogerpon 8). Those Pokémon were sampled as in Arceus (`oracle-sets.jsonl`).

The machine's 1-minute load averaged 9.0 on 10 cores (most 13.6), well above what 2 workers produce: another job shared the CPU. Neither arm timed out.

## Verdict

**Fail.** +5.2 points clears the 3-point gap, but p = 0.074 misses p<0.05. Even perfect knowledge of revealed sets is not shown to beat Arceus on 500 battles. The evidence filters (`setpred-filters`) recover only a small part of the sampler's gap to the truth in the offline audit (+0.5 points on exact set). That falls short of the oracle's knowledge, so no battle test of them is warranted under this bar.

## Files

`run.sh`, `summarize.py`, `summary.json`, `paired.out`, `arceus-oracle.{jsonl,out}`, `arceus-plain.{jsonl,out}`, `oracle-sets.jsonl`, `loadavg.txt`, `start.txt`, `mid.txt`, `end.txt`.
