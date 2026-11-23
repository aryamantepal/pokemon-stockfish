#!/bin/zsh
# Free ($0, no LLM). usage: run.sh <depth> <topk> <samples> <samples2> <matches> <results.jsonl> [benchmark]
# Runs pokechamp_nollm (lambda 1.0) against the benchmark (default Mewtwo, v1-search) on local Showdown, 60 s clock.
cd /Users/aryamantepal/Documents/pokemon-stockfish/.claude/worktrees/agent-a5065f933ff8d5aa3
export SHOWDOWN_DIR=/Users/aryamantepal/Documents/pokemon-stockfish/.showdown
export LANGFUSE_HOST= LANGFUSE_BASE_URL= PYTHONPATH=$PWD
export POKECHAMP_DEPTH=$1 POKECHAMP_TOPK=$2 POKECHAMP_SAMPLES=$3 POKECHAMP_SAMPLES2=$4 POKECHAMP_LAMBDA=1.0
exec /Users/aryamantepal/Documents/pokemon-stockfish/.venv/bin/python -m arena.run \
  --challenger agents/pokechamp_nollm/agent.py --benchmark ${7:-v1-search} --engine showdown \
  --matches $5 --timeout 60 --results-jsonl $6
