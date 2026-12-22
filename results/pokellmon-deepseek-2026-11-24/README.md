# PokéLLMon + DeepSeek live smoke test — 2026-11-24

Two local Showdown battles against Alakazam (`HeuristicBot-v0`) in
`gen9randombattlelongtimer`, using `deepseek-flash` with thinking disabled,
three independent samples per decision, temperature 0.7 and 80 output tokens.
The maintainer explicitly authorized this two-battle run up to $0.50.

**Outcome:** the integration completed both battles without operational failures,
but the immunity mistake warrants further work before a larger strength test.
No additional paid runs were performed.

| Battle | Result | Turns | API calls | Conservative cost |
|---|---|---:|---:|---:|
| 17733 | Loss | 9 | 39 | $0.106663 |
| 17739 | Win | 25 | 87 | $0.272337 |
| Total | 1–1 | 34 | 126 | $0.379000 |

No API errors, invalid actions, timeouts, forfeits or heuristic fallback battles.
Mean decision latency was 4.81 seconds; maximum was 13.64 seconds. There were
1,260,309 input tokens and 756 output tokens. Accounting uses peak, uncached
rates ($0.30/M input, $1.20/M output), so this is an upper estimate rather than
an invoice; caching and off-peak discounts are not applied. Rates verified at
https://api-docs.deepseek.com/quick_start/pricing/ on the test date.

## Observations

- In battle 17733, Sawsbuck repeatedly used Double-Edge into Spectrier's Ghost
  immunity on turns 2 and 3, allowing Nasty Plot setup and a sweep. The prompt
  correctly supplied a Normal-type multiplier of zero and other legal attacks.
  This is a decision-quality failure, not an absent type-chart entry.
- In battle 17739, Conkeldurr finished the last two opponents with Mach Punch.
- Across these battles, the agent never voluntarily switched or Terastallized.
  Two battles cannot establish whether this is a general tendency.
- The repeated immunity mistake makes explicit event feedback and clearer
  action-level matchup information useful next experiments. No changes were
  made to the prompt during this run.

This is an integration smoke test, not evidence of a 50% true win rate or paper
reproduction. Random teams were not seeded or paired. Protocol logs, per-battle
JSONL and summary.json are saved here; full prompts/responses and the budget
ledger remain under the ignored `logs/pokellmon-deepseek-2026-11-24/` directory.
`run.py` records the procedure; another paid run requires fresh approval.

## Artifacts and implementation

- [Per-battle results](battles.jsonl) and [aggregate metrics](summary.json).
- [Loss replay protocol](battle-gen9randombattlelongtimer-17733.log) and
  [win replay protocol](battle-gen9randombattlelongtimer-17739.log).
- [Run script](run.py) and [console output](run.out).
- [Agent setup and differences from the paper](https://github.com/aryamantepal/pokemon-stockfish/blob/3f06c06166d7/agents/pokellmon/README.md).

The implementation is independent of upstream PokéLLMon source. It uses Gen 9,
local Showdown knowledge, snapshot feedback and a selectable LLM; it does not
reproduce the paper’s GPT-4/Gen 8 configuration or full protocol-event feedback.
The code and report were developed on branch `pokellmon-results`, based on
`99e2660`, and moved onto main for review. Offline validation: 44 tests passed across `test_pokellmon.py` and
`test_llm.py`, including the DeepSeek non-thinking request setting.
