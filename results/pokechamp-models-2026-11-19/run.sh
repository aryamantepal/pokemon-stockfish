#!/bin/zsh
# usage: run.sh <agent file> <provider> <model> <usd cap> <matches> <logdir> <results> <benchmark>
cd /Users/aryamantepal/Documents/pokemon-stockfish
set -a; source .env.local; set +a
export LANGFUSE_HOST= LANGFUSE_BASE_URL= PYTHONPATH=$PWD
export ARENA_LLM_DAILY_TOKENS=0
export POKECHAMP_PROVIDER=$2 POKECHAMP_MODEL=$3 ARENA_LLM_DAILY_USD=$4 ARENA_LLM_LOG_DIR=$6
exec python -m arena.run --challenger $1 --benchmark $8 --engine showdown --matches $5 --timeout 60 --results-jsonl $7
