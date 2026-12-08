#!/bin/bash
# usage: run.sh BATCH  (1: control + depth2/argmax; 2: depth2/sample + depth1/argmax). Two arms at once, 1 worker each.
cd "$(dirname "$0")/../.." || exit 1
export LANGFUSE_HOST= PYTHONPATH=$PWD
PY=/Users/aryamantepal/Documents/pokemon-stockfish/.venv/bin/python
D=results/arceus-nash-2026-12-07
arm() { # name challenger mode play
  ARCEUS_NASH_MODE=$3 ARCEUS_NASH_PLAY=$4 $PY -m arena.run --challenger $2 --benchmark v1-search --engine local \
    --workers 1 --timeout 10 --matches 300 --seed 175000 --results-jsonl $D/$1.jsonl > $D/$1.out 2>&1 &
  PIDS="$PIDS $!"
}
uptime > $D/load-start-$1.txt
if [ "$1" = 1 ]; then
  arm control v2-pokechamp depth2 argmax
  arm d2-argmax agents/arceus_nash/agent.py depth2 argmax
else
  arm d2-sample agents/arceus_nash/agent.py depth2 sample
  arm d1-argmax agents/arceus_nash/agent.py depth1 argmax
fi
( while kill -0 $PIDS 2>/dev/null; do uptime >> $D/load-samples-$1.txt; sleep 60; done ) &
wait $PIDS
uptime > $D/load-end-$1.txt
