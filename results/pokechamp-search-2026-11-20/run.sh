#!/bin/zsh
# usage: run.sh <agent> <samples> <lambda> <benchmark> <matches> <results.jsonl>   (no LLM, $0)
cd /Users/aryamantepal/Documents/pokemon-stockfish
export LANGFUSE_HOST= LANGFUSE_BASE_URL= PYTHONPATH=$PWD
export POKECHAMP_SAMPLES=$2 POKECHAMP_LAMBDA=$3
exec python -m arena.run --challenger $1 --benchmark $4 --engine showdown --matches $5 --timeout 60 --results-jsonl $6
