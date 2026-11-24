#!/bin/zsh
# PAID (DeepSeek, capped) and a free control, side by side, 100 battles each vs Mewtwo (v1-search), 60 s clock.
# usage: run.sh <usd cap>
# 1. propose: depth-2 search (top 2, 2 sims at turn 2, N=8, lambda 1.0) with DeepSeek (deepseek-chat) proposing our candidates.
# 2. control: the same search with no LLM (pokechamp_nollm).
cd "$(dirname "$0")/../.."
D=results/pokechamp-phase1-2026-11-24
set -a; source /Users/aryamantepal/Documents/pokemon-stockfish/.env.local; set +a
export SHOWDOWN_DIR=/Users/aryamantepal/Documents/pokemon-stockfish/.showdown
export LANGFUSE_HOST= LANGFUSE_BASE_URL= PYTHONPATH=$PWD
export POKECHAMP_DEPTH=2 POKECHAMP_TOPK=2 POKECHAMP_SAMPLES2=2 POKECHAMP_SAMPLES=8 POKECHAMP_LAMBDA=1.0
PY=/Users/aryamantepal/Documents/pokemon-stockfish/.venv/bin/python
echo "start $(date)"
POKECHAMP_PROVIDER=deepseek POKECHAMP_MODEL=deepseek-chat POKECHAMP_LLM_ROLE=propose POKECHAMP_RUN_TAG=phase1 \
  POKECHAMP_TOTAL_USD=$1 ARENA_LLM_DAILY_TOKENS=0 ARENA_LLM_LOG_DIR=$D/llm-propose \
  $PY -m arena.run --challenger agents/pokechamp_ablation/agent.py --benchmark v1-search --engine showdown \
  --matches 100 --timeout 60 --results-jsonl $D/propose.jsonl > $D/propose.out 2>&1 &
$PY -m arena.run --challenger agents/pokechamp_nollm/agent.py --benchmark v1-search --engine showdown \
  --matches 100 --timeout 60 --results-jsonl $D/control.jsonl > $D/control.out 2>&1 &
wait
echo "done $(date)"
