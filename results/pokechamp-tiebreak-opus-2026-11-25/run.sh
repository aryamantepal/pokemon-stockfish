#!/bin/zsh
# usage: run.sh <tiebreak|control> <matches> <usd cap>
#   tiebreak: agents/pokechamp_tiebreak with Claude Opus 5.5 (low effort) breaking near-ties, N=8, lambda 1.0, depth 1
#   control:  agents/pokechamp_nollm, same search, no LLM ($0)
# Both vs Mewtwo (v1-search), gen9randombattle, local Showdown, 60 s clock. Paid: approved 2026-11-25 ($15-20 for Opus).
cd "$(dirname "$0")/../.."
D=results/pokechamp-tiebreak-opus-2026-11-25
RUN=$1 MATCHES=$2 CAP=$3
export LANGFUSE_HOST= LANGFUSE_BASE_URL= PYTHONPATH=$PWD SHOWDOWN_DIR=/Users/aryamantepal/Documents/pokemon-stockfish/.showdown
export POKECHAMP_SAMPLES=8 POKECHAMP_LAMBDA=1.0
if [[ $RUN == tiebreak ]]; then
  set -a; source .env.local; set +a   # ANTHROPIC_API_KEY; never echoed
  export LANGFUSE_HOST= LANGFUSE_BASE_URL=
  export POKECHAMP_PROVIDER=anthropic POKECHAMP_MODEL=claude-opus-5-5 POKECHAMP_TOTAL_USD=$CAP
  export POKECHAMP_PRICE_IN=4 POKECHAMP_PRICE_OUT=20 POKECHAMP_TIE_MAX_TOKENS=1024
  export POKECHAMP_EXTRA_BODY='{"output_config": {"effort": "low", "format": {"type": "json_schema", "schema": {"type": "object", "properties": {"score": {"type": "integer"}}, "required": ["score"], "additionalProperties": false}}}}'
  export POKECHAMP_RUN_TAG=run ARENA_LLM_DAILY_TOKENS=0 ARENA_LLM_LOG_DIR=$D/llm-tiebreak
  AGENT=agents/pokechamp_tiebreak/agent.py
else
  AGENT=agents/pokechamp_nollm/agent.py
fi
exec /Users/aryamantepal/Documents/pokemon-stockfish/.venv/bin/python -m arena.run --challenger $AGENT --benchmark v1-search --engine showdown \
  --matches $MATCHES --timeout 60 --battle-timeout 2400 --results-jsonl $D/$RUN.jsonl > $D/$RUN.out 2>&1
