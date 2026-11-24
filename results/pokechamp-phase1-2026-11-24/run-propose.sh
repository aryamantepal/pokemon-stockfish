#!/bin/zsh
# PAID (DeepSeek, capped): the propose half of run.sh again, after asking the LLM only at the root (bug-every-node/ has the first try).
# usage: run-propose.sh <usd cap>. The budget file in llm-propose/ carries the first try's spend, so the cap covers both.
cd "$(dirname "$0")/../.."
D=results/pokechamp-phase1-2026-11-24
set -a; source /Users/aryamantepal/Documents/pokemon-stockfish/.env.local; set +a
export SHOWDOWN_DIR=/Users/aryamantepal/Documents/pokemon-stockfish/.showdown
export LANGFUSE_HOST= LANGFUSE_BASE_URL= PYTHONPATH=$PWD
export POKECHAMP_DEPTH=2 POKECHAMP_TOPK=2 POKECHAMP_SAMPLES2=2 POKECHAMP_SAMPLES=8 POKECHAMP_LAMBDA=1.0
echo "start $(date)"
POKECHAMP_PROVIDER=deepseek POKECHAMP_MODEL=deepseek-chat POKECHAMP_LLM_ROLE=propose POKECHAMP_RUN_TAG=phase1 \
  POKECHAMP_TOTAL_USD=$1 ARENA_LLM_DAILY_TOKENS=0 ARENA_LLM_LOG_DIR=$D/llm-propose \
  /Users/aryamantepal/Documents/pokemon-stockfish/.venv/bin/python -m arena.run --challenger agents/pokechamp_ablation/agent.py \
  --benchmark v1-search --engine showdown --matches 100 --timeout 60 --results-jsonl $D/propose.jsonl > $D/propose.out 2>&1
echo "done $(date)"
