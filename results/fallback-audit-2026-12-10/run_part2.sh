#!/bin/bash
# Finishes the two runs a 13-hour SIGSTOP broke (see README): fresh processes, same seeds, from the first
# battle after the one in flight at the pause (Arceus 360, ArceusCPU 419, both dropped). Run from the repo root.
set -u
D=results/fallback-audit-2026-12-10
export LANGFUSE_HOST=
PY=.venv/bin/python
$PY -m arena.run --challenger v2-pokechamp --benchmark v1-search --engine local --workers 1 --timeout 10 \
  --matches 140 --first-battle 361 --seed 173000 --results-jsonl $D/arceus-vs-mewtwo-part2.jsonl > $D/arceus-vs-mewtwo-part2.out 2>&1 &
$PY -m arena.run --challenger v2-pokechamp-cpu --benchmark v1-search --engine local --workers 1 \
  --matches 81 --first-battle 420 --seed 173000 --results-jsonl $D/arceuscpu-vs-mewtwo-part2.jsonl > $D/arceuscpu-vs-mewtwo-part2.out 2>&1 &
wait
