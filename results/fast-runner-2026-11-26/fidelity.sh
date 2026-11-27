#!/bin/zsh
# Fidelity check: the same agent pair through the Showdown server path (--engine showdown) and the local runner
# (--engine local), 300 battles each. Free ($0, no LLM). Needs a private Showdown server on port 18123:
#   cd <worktree>/.showdown && node pokemon-showdown start --no-security 18123
cd "$(dirname "$0")/../.."
D=results/fast-runner-2026-11-26
export LANGFUSE_HOST= LANGFUSE_BASE_URL= PYTHONPATH=$PWD
PY=/Users/aryamantepal/Documents/pokemon-stockfish/.venv/bin/python
SERVER=localhost:18123
N=300

echo "start $(date)"
# Pair A: v0-heuristic vs random (cheap), one run after the other
$PY -m arena.run --challenger v0-heuristic --benchmark random --engine showdown --server $SERVER --matches $N --results-jsonl $D/fid-a-server.jsonl > $D/fid-a-server.out 2>&1
$PY -m arena.run --challenger v0-heuristic --benchmark random --engine local --workers 4 --matches $N --results-jsonl $D/fid-a-local.jsonl > $D/fid-a-local.out 2>&1

# Pair B: v1-search vs v0-heuristic. The server path and a one-worker local run play at the same time (the same
# extra load on each), then the four-worker local run plays alone.
$PY -m arena.run --challenger v1-search --benchmark v0-heuristic --engine showdown --server $SERVER --matches $N --results-jsonl $D/fid-b-server.jsonl > $D/fid-b-server.out 2>&1 &
$PY -m arena.run --challenger v1-search --benchmark v0-heuristic --engine local --workers 1 --matches $N --results-jsonl $D/fid-b-local1.jsonl > $D/fid-b-local1.out 2>&1 &
wait
$PY -m arena.run --challenger v1-search --benchmark v0-heuristic --engine local --workers 4 --matches $N --results-jsonl $D/fid-b-local4.jsonl > $D/fid-b-local4.out 2>&1
echo "done $(date)"
