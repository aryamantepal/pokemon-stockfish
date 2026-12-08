# Porimon-style agent: decision evals and battles (part of #179)

`agents/porimon/agent.py`: an LLM agent that sees this battle's log and the opponent's habits (short-term memory), notes from earlier battles retrieved by species and matchup (long-term memory), and our damage calculator's numbers. The model picks one number from the list of legal actions. Any other answer gets one reminder, then `HeuristicBot` plays the turn, so every move is legal.

**Money spent: $1.65 of the $20 cap** (DeepSeek `deepseek-chat`, 3,551 calls in total including the 145 Codex calls at $0; summed from `logs/llm` by cost per call). Codex used no API money. Nothing else was called. Per battle: about 26 to 30 calls and $0.012 to $0.015.

## Result in one paragraph

Porimon with DeepSeek chat wins 45% of 40 battles against Alakazam (Wilson 31% to 60%) and 12% of 40 against Mewtwo (5% to 26%), on `gen9randombattlelongtimer`. Alakazam beats Mewtwo about 78% of the time, so against Mewtwo it is where a weak agent lands, not above it. On the decision-level suite it picks a good action first about as often as chance (32% against 22% chance, 25 cases) and no better than the no-LLM baseline (28%). The long-term memory made no measurable difference (12% with it, 8% without, 40 battles each; the intervals overlap almost completely). The model almost never calls the calculator when it can, and the version that has to ask is worse. This agrees with the earlier finding for PokeChamp: an LLM in the loop has not beaten the no-LLM search.

## Decision-level suite (`tests/evals`, 25 propose cases, 30 legality cases, 5 known-failure cases)

Porimon plays one action, so the number that compares is "the first candidate is a good action" (new row `propose/recall (first candidate only)`). The older "as shipped" rows score PokeChamp's three-item shortlist and are not comparable to a single pick. Chance for a single pick is 22%. With 25 cases a rate is about 15 points wide on each side, so only large gaps mean anything.

| agent and model | first candidate good (25) | legal (30) | known failures, propose (5) | tokens per case | USD per case | seconds per case |
|---|---|---|---|---|---|---|
| no-LLM baseline (`evals-heuristic`) | 28% (7) | 100% | 4 | 0 | 0 | 0.2 |
| PokeChamp propose role, Codex (`evals-pokechamp-codex-propose`) | 36% (9) | n/a, see the 2026-12-06 run | n/a | 19,130 | 0 | 22.8 |
| Porimon, calculator report in the prompt, DeepSeek | 32% (8) | 100% | 4 | 1,176 | 0.0004 | 1.4 |
| Porimon, calculator as a tool, DeepSeek | 12% (3) | 100% | 4 | 691 | 0.0003 | 1.4 |
| Porimon, report in the prompt, Codex | 44% (11) | 100% | 4 | 19,968 | 0 | 16.2 |
| Porimon, calculator as a tool, Codex | 32% (8) | 100% | 4 | 19,340 | 0 | 24.0 |

The earlier PokeChamp results on the full suite (`results/pokechamp-evals-2026-12-06-codex/`): propose 64% as shipped for Codex against 60% for the no-LLM roles (a three-item shortlist plus HeuristicBot's pick), predict 83% against 97%, leaf scores that disagree with themselves, 5 to 15 s a call. Porimon has no predict or evaluate role, so those tags are skipped for it.

Things to know:

* Predict, evaluate and "pair order" do not apply to Porimon. The suite skips them for this backend.
* Memory is empty in this suite: a recorded position has no earlier turns and the note store is a fresh directory. The suite measures the prompt, the calculator and the answer format, not memory.
* The "legal" column checks the model's own last reply (a listed action number), not the fallback's move, so a bad answer shows up even though the agent would have played legally. There were none in 30 cases for any of the four runs.
* In tools mode the number of calls per case is 1.0 for both models: neither called the calculator on these positions. The tool-mode rows are the same prompt as the report mode minus the numbers, which is why they are worse, not evidence that tools hurt.
* The propose ground truth is the best action under `HeuristicBot` playouts, and the single pick is scored against at most a few "good" actions. It is noisy and favours plain damage (see `tests/evals/README.md`). Codex at 44% against DeepSeek at 32% is 3 cases and within noise.

## Battles (`gen9randombattlelongtimer`, local Showdown simulator, 1 worker, per-decision clock 300 s)

Random teams, not paired. Files are the `--results-jsonl` output, one line per battle with outcome, turns, calls, tokens and USD.

| run | model | memory | opponent | wins | rate (Wilson 95%) | LLM fallback battles | timeouts | calls per battle | USD per battle | mean decision latency |
|---|---|---|---|---|---|---|---|---|---|---|
| `deepseek-alakazam` | deepseek-chat | on, notes grow over the 40 battles | Alakazam (`v0-heuristic`) | 18 / 40 | 45% (31% to 60%) | 0 | 0 | 25.6 | 0.012 | 1.4 s |
| `deepseek-mewtwo` | deepseek-chat | on, fresh notes | Mewtwo (`v1-search`) | 5 / 40 | 12% (5% to 26%) | 1 | 0 | 29.7 | 0.015 | 1.4 s |
| `deepseek-nomemory-mewtwo` | deepseek-chat | off | Mewtwo | 3 / 40 | 8% (3% to 20%) | 0 | 0 | 25.7 | 0.012 | 1.5 s |
| `codex-alakazam` | gpt-6-luna (low effort) | on | Alakazam | 3 / 8 | 38% (14% to 69%) | 0 | 0 | 27 | 0 | 6.1 s |
| `smoke-battle` | deepseek-chat | on | Alakazam | 1 / 1 | not a sample | 0 | 0 | 22 | 0.011 | 1.2 s |

* One DeepSeek battle against Mewtwo went to the fallback: the model wrote a long thought, hit the 400-token limit and left no action. The table counts that battle as played.
* Alakazam is the weakest reference that matters here (69% overall in the baselines; 50% against itself). 18 of 40 is not distinguishable from an even game with Alakazam, nor from a weaker agent.
* Memory on against off, both against Mewtwo: 5/40 against 3/40. A difference this small needs several hundred battles to see, and the opponent's Pokémon come from random sets, so notes on a species' moves rarely repeat across 40 battles. I did not run more because the question is whether it is worth the effort, and there is no sign it is.
* Cost per battle is small because DeepSeek chat prompts are about 1,200 tokens. Codex adds about 19,000 tokens of its own instructions to every call and runs at 6 s a decision.

## What was built

* `agents/porimon/agent.py`: the agent. Settings by environment (`PORIMON_PROVIDER`, `PORIMON_MODEL`, `PORIMON_TOOLS=precomputed|tools`, `PORIMON_MEMORY_DIR`, `PORIMON_REFLECT`). Default DeepSeek chat with the report in the prompt.
* `agents/porimon/tools.py`: damage range per move as a percentage of max HP over the damage roll, hits to KO with accuracy, speed order, and the same for each bench Pokémon; and a `damage_calc` tool the model can call up to four times a decision (a fifth call counts as a bad answer, so a loop cannot run forever). Reuses `pkmn_engine/damage_calc.py` and SearchBot's stand-in attacks for unrevealed opponent moves.
* `agents/porimon/memory.py`: `BattleMemory` (last turns' results from `state.last_turn_moves` and HP changes, opponent move and switch counts) and `NoteStore` (JSON lines under `PORIMON_MEMORY_DIR`, default `logs/porimon`, ignored by git). After a battle it writes the opponent's revealed sets, how each matchup went and, with `PORIMON_REFLECT=1`, a lesson of at most 40 words from one extra model call. Retrieval is by species: the opponent's earlier moves, the last two matchups with the same two actives (or the same opponent), and lessons that name the opponent.
* `arena/runner.py`: `battle_record` calls `battle_finished(battle_id, outcome)` on an agent that has it, so Porimon learns the result. A harness that never calls it (the hosted remote runner) gets a guess from the last position at the next `reset`.
* `tests/evals`: backends `porimon:<provider>/<model>` and `porimon-tools:<provider>/<model>`, the row "first candidate only", and skips for roles a backend does not have. `tests/test_porimon.py`: 28 tests over `FakeLLM`; none calls a model.
* Not reused from PokéLLMon (removed in #135): its three-vote sampling and move-effect text. The JSON action answer and the retry idea are the same in spirit.

## Reproduce

```bash
export LANGFUSE_HOST= SHOWDOWN_DIR=.showdown PYTHONPATH=$PWD
# decision suite; a paid model needs --eval-allow-spend --eval-max-usd N and its key in the environment
pytest tests/evals --run-evals --eval-backend porimon:deepseek/deepseek-chat --eval-allow-spend --eval-max-usd 3
ARENA_LLM_DAILY_TOKENS=0 pytest tests/evals --run-evals --eval-backend porimon:codex/gpt-6-luna
# battles
python -m arena.run --challenger agents/porimon/agent.py --benchmark v1-search --matches 40 \
  --format gen9randombattlelongtimer --engine local --workers 1 --timeout 300 --results-jsonl out.jsonl
```

## Not done

No paid model other than DeepSeek chat was tried, no prompt iteration after the first run (the numbers above are the first design, not a tuned one), and no battle was played with the tool mode. A stronger model, or a version that searches with the calculator, may do better; the decision suite says the plain prompt is at the level of the no-LLM baseline.
