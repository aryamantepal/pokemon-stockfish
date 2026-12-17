#!/bin/zsh
# #198 wide-search retest: ArceusBudget at the wide setting (4 of our actions, 3 replies deepened) and at Arceus's own
# setting (2 and 2), each against Mewtwo on the same 1,000 seeds, fresh ones (seed 215000; #215 used 198500).
# One arm after the other, 2 workers, each agent in its own process, load average every 15 s. Run under `caffeinate -i`.
set -u
OUT=${OUT:-results/wide-1000}
PY=${PY:-.venv/bin/python}
( while true; do echo "$(date -u +%FT%TZ) $(sysctl -n vm.loadavg)"; sleep 15; done >> $OUT/loadavg.txt ) &
L=$!
arm() {  # name samples samples2 top_k top_k_replies
  echo "$1 start $(date -u +%FT%TZ)" >> $OUT/times.txt
  ARCEUS_SAMPLES=$2 ARCEUS_SAMPLES2=$3 ARCEUS_TOP_K=$4 ARCEUS_TOP_K_REPLIES=$5 \
    $PY -m arena.run --challenger agents/arceus_budget/agent.py --benchmark v1-search --engine local --workers 2 \
    --matches 1000 --seed 215000 --timeout 10 --results-jsonl $OUT/$1.jsonl > $OUT/$1.out 2>&1
  echo "$1 end $(date -u +%FT%TZ)" >> $OUT/times.txt
}
arm wide 8 2 4 3   # the #215 wide setting
arm base 8 2 2 2   # Arceus's own setting, the depth-2 control
kill $L
$PY -m arena.paired $OUT/wide.jsonl $OUT/base.jsonl > $OUT/paired.out
