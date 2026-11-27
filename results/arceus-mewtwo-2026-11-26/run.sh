#!/bin/zsh
# Free ($0, no LLM). Arceus (v2-pokechamp) against Mewtwo (v1-search) on main as of 4917a84 (after #146 and #151),
# with the settings of the 712/1,310 measurement (results/pokechamp-depth-k-2026-11-25/run.sh): gen9randombattle,
# 60 s clock. Played on the local runner (arena/local.py) with 2 battles at a time; a third battle (another session's
# runs against Arceus) shared the machine, so the load matches the depth-k stages' three runs side by side.
#   results/arceus-mewtwo-2026-11-26/run.sh [battles]
cd "$(dirname "$0")/../.."
D=results/arceus-mewtwo-2026-11-26
export LANGFUSE_HOST= LANGFUSE_BASE_URL= PYTHONPATH=$PWD
export ARCEUS_SIM_WORKERS=1  # one Node simulator process, as the earlier measurement and the hosted Arceus have
N=${1:-300}
exec /Users/aryamantepal/Documents/pokemon-stockfish/.venv/bin/python -m arena.run \
  --challenger v2-pokechamp --benchmark v1-search --engine local --workers 2 \
  --matches $N --timeout 60 --results-jsonl $D/arceus-vs-mewtwo.jsonl > $D/arceus-vs-mewtwo.out 2>&1
