#!/bin/zsh
# Free ($0, no LLM). usage: run.sh <name> <depth> <topk> <matches> [extra env assignments...]
# pokechamp_nollm (lambda 1.0, 8 sims per pair, 2 at deeper turns) vs Mewtwo (v1-search), local Showdown, 60 s clock.
cd "$(dirname "$0")/../.."
D=results/pokechamp-depth-k-2026-11-25
name=$1 depth=$2 topk=$3 n=$4; shift 4
export SHOWDOWN_DIR=/Users/aryamantepal/Documents/pokemon-stockfish/.showdown
export LANGFUSE_HOST= LANGFUSE_BASE_URL= PYTHONPATH=$PWD
export POKECHAMP_DEPTH=$depth POKECHAMP_TOPK=$topk POKECHAMP_SAMPLES=8 POKECHAMP_SAMPLES2=2 POKECHAMP_LAMBDA=1.0
for kv in "$@"; do export "$kv"; done
exec /Users/aryamantepal/Documents/pokemon-stockfish/.venv/bin/python -m arena.run \
  --challenger agents/pokechamp_nollm/agent.py --benchmark v1-search --engine showdown \
  --matches $n --timeout 60 --results-jsonl $D/$name.jsonl > $D/$name.out 2>&1
