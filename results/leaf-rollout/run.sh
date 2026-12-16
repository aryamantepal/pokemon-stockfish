#!/bin/zsh
# #140 leaf value experiment: ArceusRollout v Mewtwo on seed 216600, 500 battles, 2 workers, one load sample a minute.
# The control arm (plain Arceus, same flags) was run once by the coordinator: results/leaf-control-216600/control.jsonl.
set -u
OUT=${OUT:-results/leaf-rollout}
PY=${PY:-/Users/aryamantepal/Documents/pokemon-stockfish/.venv/bin/python}
export SHOWDOWN_DIR=${SHOWDOWN_DIR:-/Users/aryamantepal/Documents/pokemon-stockfish/.showdown} LANGFUSE_HOST= PYTHONPATH=.
( while true; do echo "$(date -u +%FT%TZ) $(sysctl -n vm.loadavg)" >> $OUT/loadavg.txt; sleep 60; done ) &
L=$!
date -u +%FT%TZ > $OUT/start.txt
$PY -m arena.run --challenger agents/arceus_rollout/agent.py --benchmark v1-search --engine local --seed 216600 \
  --timeout 10 --workers 2 --matches 500 --results-jsonl $OUT/treatment.jsonl > $OUT/treatment.out 2>&1
date -u +%FT%TZ > $OUT/end.txt
kill $L
