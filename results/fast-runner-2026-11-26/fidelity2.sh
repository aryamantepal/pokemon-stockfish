#!/bin/zsh
# Pair B again with one run at a time. In fidelity.sh the server path and the one-worker local run played at the same
# time, and Mewtwo fell back to the fast sim in most decisions in both, so this plays them one after the other.
# Needs the private Showdown server on port 18123 (see fidelity.sh).
cd "$(dirname "$0")/../.."
D=results/fast-runner-2026-11-26
export LANGFUSE_HOST= LANGFUSE_BASE_URL= PYTHONPATH=$PWD
PY=/Users/aryamantepal/Documents/pokemon-stockfish/.venv/bin/python
N=300

echo "start $(date)"
$PY -m arena.run --challenger v1-search --benchmark v0-heuristic --engine showdown --server localhost:18123 --matches $N --results-jsonl $D/fid-b-server-alone.jsonl > $D/fid-b-server-alone.out 2>&1
$PY -m arena.run --challenger v1-search --benchmark v0-heuristic --engine local --workers 1 --matches $N --results-jsonl $D/fid-b-local1-alone.jsonl > $D/fid-b-local1-alone.out 2>&1
echo "done $(date)"
