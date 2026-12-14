#!/bin/zsh
# #198 oracle-set ceiling test: OracleArceus (sees the true sets of the opponent Pokémon it has seen), then plain
# Arceus, against Mewtwo on the same 500 seeds, one arm after the other, 2 workers, each agent in its own process,
# load average every 15 s. Run under `caffeinate -i`.
set -u
OUT=${OUT:-results/oracle-sets}
PY=${PY:-.venv/bin/python}
( while true; do echo "$(date -u +%FT%TZ) $(sysctl -n vm.loadavg)"; sleep 15; done >> $OUT/loadavg.txt ) &
L=$!
date -u +%FT%TZ > $OUT/start.txt
ORACLE_SET_LOG=$OUT/oracle-sets.jsonl $PY -m arena.run --challenger agents/arceus_oracle/agent.py --benchmark v1-search \
  --engine local --oracle-teams --workers 2 --matches 500 --seed 198500 --timeout 10 \
  --results-jsonl $OUT/arceus-oracle.jsonl > $OUT/arceus-oracle.out 2>&1
date -u +%FT%TZ > $OUT/mid.txt
$PY -m arena.run --challenger v2-pokechamp --benchmark v1-search --engine local --workers 2 \
  --matches 500 --seed 198500 --timeout 10 --results-jsonl $OUT/arceus-plain.jsonl > $OUT/arceus-plain.out 2>&1
date -u +%FT%TZ > $OUT/end.txt
kill $L
$PY -m arena.paired $OUT/arceus-oracle.jsonl $OUT/arceus-plain.jsonl | tee $OUT/paired.out
$PY $OUT/summarize.py $OUT > $OUT/summary.json
