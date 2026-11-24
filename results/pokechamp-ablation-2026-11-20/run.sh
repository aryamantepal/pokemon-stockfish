#!/bin/zsh
# usage: run.sh <role> <usd cap> <matches>    DeepSeek in one role, N=8, lambda=1.0, vs Mewtwo
cd /Users/aryamantepal/Documents/pokemon-stockfish
D=results/pokechamp-ablation-2026-11-20
set -a; source .env.local; set +a
export LANGFUSE_HOST= LANGFUSE_BASE_URL= PYTHONPATH=$PWD
export POKECHAMP_PROVIDER=deepseek POKECHAMP_MODEL=deepseek-chat POKECHAMP_LLM_ROLE=$1 POKECHAMP_TOTAL_USD=$2
export POKECHAMP_SAMPLES=8 POKECHAMP_LAMBDA=1.0 ARENA_LLM_DAILY_TOKENS=0 ARENA_LLM_LOG_DIR=$D/llm-$1
exec python -m arena.run --challenger agents/pokechamp_ablation/agent.py --benchmark v1-search --engine showdown \
  --matches $3 --timeout 60 --battle-timeout ${4:-2400} --results-jsonl $D/$1.jsonl > $D/$1.out 2>&1
