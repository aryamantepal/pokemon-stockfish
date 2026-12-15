#!/bin/zsh
# #198 search-budget test: Arceus at its own setting and at larger budgets, each against Mewtwo on the same 500 seeds,
# one arm after the other, 2 workers, each agent in its own process, load average every 15 s. Run under `caffeinate -i`.
set -u
OUT=${OUT:-results/search-budget}
PY=${PY:-.venv/bin/python}
( while true; do echo "$(date -u +%FT%TZ) $(sysctl -n vm.loadavg)"; sleep 15; done >> $OUT/loadavg.txt ) &
L=$!
arm() {  # name samples samples2 top_k top_k_replies
  echo "$1 start $(date -u +%FT%TZ)" >> $OUT/times.txt
  ARCEUS_SAMPLES=$2 ARCEUS_SAMPLES2=$3 ARCEUS_TOP_K=$4 ARCEUS_TOP_K_REPLIES=$5 \
    $PY -m arena.run --challenger agents/arceus_budget/agent.py --benchmark v1-search --engine local --workers 2 \
    --matches 500 --seed 198500 --timeout 10 --results-jsonl $OUT/$1.jsonl > $OUT/$1.out 2>&1
  echo "$1 end $(date -u +%FT%TZ)" >> $OUT/times.txt
}
arm base 8 2 2 2         # Arceus's own setting
arm samples2x 16 4 2 2   # twice the sims per pair
arm wide 8 2 4 3         # more of our actions and their replies deepened
arm samples4x 32 8 2 2   # four times the sims per pair
kill $L
for a in samples2x wide samples4x; do $PY -m arena.paired $OUT/$a.jsonl $OUT/base.jsonl > $OUT/paired-$a.out; done
