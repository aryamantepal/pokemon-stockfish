#!/bin/zsh
# #198 step 3, as played: ArceusValue and Arceus against Mewtwo on the same 200 seeds, side by side, one worker each,
# with the load average sampled every 15 s. Played from a checkout of main at 104bf8f (Mewtwo's timing fix and per-seat
# fallback counts, #196) plus this branch's agents/tinypolicy/value_{net,data,leaf}.py and agents/arceus_value/.
# Needs SHOWDOWN_DIR (a built Showdown) and ARCEUS_VALUE_NET (value_net.pt of run 20261211T060558Z).
set -u
OUT=${OUT:-results/value-net-v0-2026-12-11/step3}
date -u +%Y-%m-%dT%H:%M:%SZ > $OUT/start.txt
python -m arena.run --challenger agents/arceus_value/agent.py --benchmark v1-search --engine local \
  --workers 1 --matches 200 --seed 198300 --timeout 10 --results-jsonl $OUT/arceus-value.jsonl > $OUT/arceus-value.out 2>&1 &
A=$!
python -m arena.run --challenger v2-pokechamp --benchmark v1-search --engine local \
  --workers 1 --matches 200 --seed 198300 --timeout 10 --results-jsonl $OUT/arceus-plain.jsonl > $OUT/arceus-plain.out 2>&1 &
B=$!
while kill -0 $A 2>/dev/null || kill -0 $B 2>/dev/null; do
  echo "$(date -u +%H:%M:%S) $(sysctl -n vm.loadavg)" >> $OUT/loadavg.txt
  sleep 15
done
date -u +%Y-%m-%dT%H:%M:%SZ > $OUT/end.txt
python -m arena.paired $OUT/arceus-value.jsonl $OUT/arceus-plain.jsonl
