#!/bin/zsh
# usage: run.sh <tiebreak|control> <matches> <usd cap> [tie margin]
#   tiebreak: agents/pokechamp_tiebreak (Haiku breaks near-ties), N=8, lambda 1.0, vs Mewtwo (v1-search)
#   control:  agents/pokechamp_nollm, same search, no LLM ($0)
# Both: gen9randombattle on the local Showdown server, 60 s clock. launch.sh runs them at the same time.
cd /Users/aryamantepal/Documents/pokemon-stockfish
D=results/pokechamp-tiebreak-2026-11-21
RUN=$1 MATCHES=$2 CAP=$3
export LANGFUSE_HOST= LANGFUSE_BASE_URL= PYTHONPATH=$PWD
export POKECHAMP_SAMPLES=8 POKECHAMP_LAMBDA=1.0
if [[ $RUN == tiebreak ]]; then
  set -a; source .env.local; set +a   # ANTHROPIC_API_KEY; never echoed
  export LANGFUSE_HOST= LANGFUSE_BASE_URL=
  export POKECHAMP_PROVIDER=anthropic POKECHAMP_MODEL=claude-haiku-5-5 POKECHAMP_TOTAL_USD=$CAP
  export POKECHAMP_RUN_TAG=run ARENA_LLM_DAILY_TOKENS=0 ARENA_LLM_LOG_DIR=$D/llm-tiebreak
  [[ -n $4 ]] && export POKECHAMP_TIE_MARGIN=$4
  AGENT=agents/pokechamp_tiebreak/agent.py
else
  AGENT=agents/pokechamp_nollm/agent.py
fi
exec .venv/bin/python -m arena.run --challenger $AGENT --benchmark v1-search --engine showdown \
  --matches $MATCHES --timeout 60 --battle-timeout 2400 --results-jsonl $D/$RUN.jsonl > $D/$RUN.out 2>&1
