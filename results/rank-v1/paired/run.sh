#!/bin/zsh
# #198 v1 step 5, as played: ArceusRank, then plain Arceus, against Mewtwo on the same 500 seeds, one arm after the
# other, 2 workers, each agent in its own process (arena.local's default), load average every 15 s.
set -u
OUT=${OUT:-results/rank-v1/paired}
PY=${PY:-python}
( while true; do echo "$(date -u +%FT%TZ) $(sysctl -n vm.loadavg)"; sleep 15; done >> $OUT/loadavg.txt ) &
L=$!
date -u +%FT%TZ > $OUT/start.txt
$PY -m arena.run --challenger agents/arceus_rank/agent.py --benchmark v1-search --engine local --workers 2 \
  --matches 500 --seed 198500 --timeout 10 --results-jsonl $OUT/arceus-rank.jsonl > $OUT/arceus-rank.out 2>&1
date -u +%FT%TZ > $OUT/mid.txt
$PY -m arena.run --challenger v2-pokechamp --benchmark v1-search --engine local --workers 2 \
  --matches 500 --seed 198500 --timeout 10 --results-jsonl $OUT/arceus-plain.jsonl > $OUT/arceus-plain.out 2>&1
date -u +%FT%TZ > $OUT/end.txt
kill $L
$PY -m arena.paired $OUT/arceus-rank.jsonl $OUT/arceus-plain.jsonl
