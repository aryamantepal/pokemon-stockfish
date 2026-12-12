#!/bin/bash
# Three 500-battle baselines, side by side, one worker each, same seeds. Run from the repo root.
set -u
D=results/fallback-audit-2026-12-10
export LANGFUSE_HOST=
PY=.venv/bin/python
( while true; do echo "$(date +%H:%M:%S) $(uptime | sed 's/.*load averages*: //')" >> $D/load.log; sleep 60; done ) &
LOAD=$!
$PY -m arena.run --challenger v2-pokechamp --benchmark v1-search --engine local --workers 1 --timeout 10 \
  --matches 500 --seed 173000 --results-jsonl $D/arceus-vs-mewtwo.jsonl > $D/arceus-vs-mewtwo.out 2>&1 &
$PY -m arena.run --challenger v2-pokechamp-cpu --benchmark v1-search --engine local --workers 1 \
  --matches 500 --seed 173000 --results-jsonl $D/arceuscpu-vs-mewtwo.jsonl > $D/arceuscpu-vs-mewtwo.out 2>&1 &
TINYPOLICY_CHECKPOINT=checkpoints/tinypolicy-full-bc/best.pt $PY -m arena.run --challenger agents/tinypolicy/agent.py \
  --benchmark v1-search --engine local --workers 1 --matches 500 --seed 173000 \
  --results-jsonl $D/tinypolicy-vs-mewtwo.jsonl > $D/tinypolicy-vs-mewtwo.out 2>&1 &
wait %2 %3 %4
kill $LOAD
