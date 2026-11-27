#!/bin/zsh
# Free ($0, no LLM). usage: run.sh <name> <matches> [extra env assignments...]
# pokechamp_nollm at Arceus's settings (depth 2, top 2, 2 worst replies, 8 sims then 2, lambda 1.0), overridable,
# against Arceus (v2-pokechamp), one battle at a time, local Showdown on port 18200 (worktree copy), 60 s clock.
cd "$(dirname "$0")/../.."
D=results/arceus-challengers-2026-11-26
name=$1 n=$2; shift 2
export SHOWDOWN_DIR=$PWD/.showdown
export LANGFUSE_HOST= LANGFUSE_BASE_URL= PYTHONPATH=$PWD
export ARCEUS_SIM_WORKERS=1
export POKECHAMP_DEPTH=2 POKECHAMP_TOPK=2 POKECHAMP_TOPK_REPLIES=2 POKECHAMP_SAMPLES=8 POKECHAMP_SAMPLES2=2 POKECHAMP_LAMBDA=1.0
for kv in "$@"; do export "$kv"; done
exec /Users/aryamantepal/Documents/pokemon-stockfish/.venv/bin/python -m arena.run \
  --challenger agents/pokechamp_nollm/agent.py --benchmark v2-pokechamp --engine showdown \
  --server localhost:18200 --matches $n --timeout 60 --results-jsonl $D/$name.jsonl > $D/$name.out 2>&1
