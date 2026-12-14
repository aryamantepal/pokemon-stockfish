#!/bin/zsh
# Smoke run for the agent processes (#198): plain Arceus against Mewtwo on battles 1-20 of #198 step 3's seeds,
# one worker, each agent in a process of its own, with the load average sampled every 15 s.
# Needs SHOWDOWN_DIR (a built Showdown).
set -u
OUT=${OUT:-results/agent-process-smoke-2026-12-11}
date -u +%Y-%m-%dT%H:%M:%SZ > $OUT/start.txt
python -m arena.run --challenger v2-pokechamp --benchmark v1-search --engine local \
  --workers 1 --matches 20 --seed 198300 --timeout 10 --results-jsonl $OUT/arceus-plain.jsonl > $OUT/arceus-plain.out 2>&1 &
A=$!
while kill -0 $A 2>/dev/null; do
  echo "$(date -u +%H:%M:%S) $(sysctl -n vm.loadavg)" >> $OUT/loadavg.txt
  sleep 15
done
date -u +%Y-%m-%dT%H:%M:%SZ > $OUT/end.txt
