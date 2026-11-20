#!/bin/zsh
# usage: run.sh <tag> <provider> <model> <usd in/M> <usd out/M> <matches> [extra request JSON]
# The LLM scores leaves only (one call per pair), 8 sims per pair, lambda=1.0, vs Mewtwo; $5 hard cap per run.
cd /Users/aryamantepal/Documents/pokemon-stockfish
D=results/pokechamp-leaf-models-2026-11-20
set -a; source .env.local; set +a
export LANGFUSE_HOST= LANGFUSE_BASE_URL= PYTHONPATH=$PWD
export POKECHAMP_LLM_ROLE=leaf POKECHAMP_RUN_TAG=$1 POKECHAMP_PROVIDER=$2 POKECHAMP_MODEL=$3
export POKECHAMP_PRICE_IN=$4 POKECHAMP_PRICE_OUT=$5 POKECHAMP_TOTAL_USD=${RUN_CAP:-5.0} POKECHAMP_EXTRA_BODY=${7:-}
export POKECHAMP_SAMPLES=8 POKECHAMP_LAMBDA=1.0 ARENA_LLM_DAILY_TOKENS=0 ARENA_LLM_LOG_DIR=$D/llm-$1
exec python -m arena.run --challenger agents/pokechamp_ablation/agent.py --benchmark v1-search --engine showdown \
  --matches $6 --timeout 60 --battle-timeout 10800 --results-jsonl $D/$1.jsonl > $D/$1.out 2>&1
