#!/bin/bash
# Plays one of the Arceus runs again after the too_slow fix, alone on the machine, on the original seeds.
# Usage, from the repo root: run_retimed.sh arceuscpu | arceus
set -u
D=results/fallback-audit-2026-12-10
export LANGFUSE_HOST=
PY=.venv/bin/python
case "$1" in
  arceuscpu) ARGS=(--challenger v2-pokechamp-cpu) ;;
  arceus) ARGS=(--challenger v2-pokechamp --timeout 10) ;;
  *) echo "usage: $0 arceuscpu|arceus"; exit 2 ;;
esac
OUT=$D/$1-vs-mewtwo-retimed
( while true; do echo "$(date +%H:%M:%S) $(uptime | sed 's/.*load averages*: //')" >> $OUT.load.log; sleep 60; done ) &
LOAD=$!
caffeinate -i $PY -m arena.run "${ARGS[@]}" --benchmark v1-search --engine local --workers 1 \
  --matches 500 --first-battle 1 --seed 173000 --results-jsonl $OUT.jsonl > $OUT.out 2>&1
STATUS=$?
kill $LOAD
exit $STATUS
