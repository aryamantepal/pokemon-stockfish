# No-LLM search against the paper's Abyssal bot (2026-11-21, $0)

The paper's Abyssal heuristic bot (sethkarten/pokechamp at `0f84c46`, MIT, (c) 2025 Seth Karten, run through `../paper-code-2026-11-20/run_vs_arena.py`) challenged `pokechamp_nollm`, 100 battles. `pokechamp_nollm` ran with N=8 and λ=1.0, served by `arena.serve` with a 60 s clock. Format `gen9randombattle`, local Showdown. `run.sh` reproduces it.

| our bot | wins vs Abyssal | 95% Wilson |
|---|---|---|
| no-LLM search (this run) | **73/100** | 64–81% |
| Mewtwo (`../paper-code-2026-11-20/`) | 78/100 | 69–85% |
| Alakazam (same) | 52/100 | 42–62% |

0 timeouts, random moves or forfeits. The slowest decision took EOF
python3 -c "
import json; r=[json.loads(l) for l in open('serve.jsonl')]; print(str(max(x['max_decision_ms'] for x in r))+' ms.')" >> README.md && cat >> README.md <<'EOF'

The paper reports PokeChamp beating Abyssal 56% with Llama 3.1 8B and 84% with GPT-4o. Those are Gen 9 OU numbers, and this run is Random Battles, so they aren't directly comparable. With no LLM, the search beats Abyssal 73%. That's above the paper's Llama 8B number and below its GPT-4o one.
