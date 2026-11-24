#!/bin/zsh
# Free ($0, no LLM). usage: run.sh <depth> <topk> <budget_ms> <matches> <results.jsonl> <decisions.jsonl> [timeout_s]
# Runs pokechamp_nollm (lambda 1.0, 8 sims per pair, 2 at the second turn) against Mewtwo (v1-search) on local Showdown,
# with the clock enforced (default 0.5 s, the CPU League's). A budget of 0 means no budget.
cd /Users/aryamantepal/Documents/pokemon-stockfish/.claude/worktrees/agent-a5065f933ff8d5aa3
export SHOWDOWN_DIR=/Users/aryamantepal/Documents/pokemon-stockfish/.showdown
export LANGFUSE_HOST= LANGFUSE_BASE_URL= PYTHONPATH=$PWD
export POKECHAMP_DEPTH=$1 POKECHAMP_TOPK=$2 POKECHAMP_BUDGET_MS=$3 POKECHAMP_SAMPLES=8 POKECHAMP_SAMPLES2=2 POKECHAMP_LAMBDA=1.0
export POKECHAMP_DECISION_LOG=$6
exec /Users/aryamantepal/Documents/pokemon-stockfish/.venv/bin/python -m arena.run \
  --challenger agents/pokechamp_nollm/agent.py --benchmark v1-search --engine showdown \
  --matches $4 --timeout ${7:-0.5} --results-jsonl $5
