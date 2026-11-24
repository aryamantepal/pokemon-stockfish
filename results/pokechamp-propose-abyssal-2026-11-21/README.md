# DeepSeek proposing our actions, against the paper's Abyssal bot (2026-11-21)

PokeChamp with DeepSeek (`deepseek-chat`) in the propose role only. The rest is `heuristic_roles`, with N=8 and λ=1.0, the same agent as the propose ablation in `../pokechamp-ablation-2026-11-20/`. It was served by `arena.serve` with a 60 s clock. The paper's Abyssal bot (sethkarten/pokechamp at `0f84c46`, MIT, (c) 2025 Seth Karten) challenged it in `gen9randombattle` on local Showdown. `run.sh 0.35 100` reproduces it.

The approved cap was $0.35. `watchdog.sh` stopped the run at $0.332, after 87 finished battles. The battle still in progress was cut off and isn't counted.

| our bot vs Abyssal | wins | 95% Wilson | cost |
|---|---|---|---|
| DeepSeek proposes (this run) | 57/87, 66% | 55–75% | $0.33 |
| no LLM (`../pokechamp-nollm-abyssal-2026-11-21/`) | 73/100, 73% | 64–81% | $0 |

The run had 2,201 LLM calls, 0 call errors, 0 timeouts, random moves or forfeits. The slowest decision took 2,073 ms. Spend was $0.0038 a battle.

The two intervals overlap, so the LLM proposer did not measurably change the win rate against Abyssal. Against Mewtwo it didn't either: 25/55 with the LLM, against about 48% for the no-LLM search.

The two runs were not played at the same time. The Showdown server can't seed Random Battles, so the teams differ between runs.
