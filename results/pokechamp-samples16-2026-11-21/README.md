# No-LLM search: 16 sims per pair vs 8 (2026-11-21, $0)

`pokechamp_nollm` with λ = 1.0 against Mewtwo (`v1-search`), local Showdown, `gen9randombattle`, 60 s clock, 150 battles each. The two runs were played side by side. `chain.sh` started them after the tiebreak run finished. Showdown can't seed Random Battles, so the two runs had different teams.

| sims per pair | wins vs Mewtwo | 95% Wilson | mean / max decision | excluded battles |
|---|---|---|---|---|
| 16 | 75/150, 50% | 42–58% | 538 ms / 1,230 ms | 0 |
| 8 | 69/150, 46% | 38–54% | 293 ms / 808 ms | 0 |

- **16 vs 8:** the 4-point difference is well inside the intervals, so 16 sims did not measurably beat 8.
- **All N=8 measurements so far:**

  | run | wins | 95% Wilson |
  |---|---|---|
  | phase 1 (4 runs at once) | 57/100 | 47–66% |
  | tiebreak control (2 at once) | 41/100 | 32–51% |
  | this run (2 at once) | 69/150 | 38–54% |
  | **pooled** | **167/350, 48%** | **42–53%** |

  The 57/100 baseline the earlier reports compare against was probably on the high side.
