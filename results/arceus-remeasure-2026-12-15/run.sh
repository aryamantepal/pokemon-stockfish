#!/bin/zsh
# #200: current Arceus and ArceusCPU, each against Mewtwo (after #196's timing fix) on the same 500 fresh seeds (200500).
# One arm after the other, 2 workers, each agent in its own process, load average every 15 s.
# WAIT_PID: start only after that process exits, so two benchmarks never share the CPU.
#
# Read-out, set before the run: an arm is stronger than Mewtwo if its Wilson 95% lower bound is above 50%.
# Otherwise it counts as level with Mewtwo, as #204 found on seed 173000.
set -u
cd ${0:A:h}/../..
OUT=${OUT:-results/arceus-remeasure-2026-12-15}
SEED=${SEED:-200500}
MATCHES=${MATCHES:-500}
WORKERS=${WORKERS:-2}
PY=.venv/bin/python
export LANGFUSE_HOST=
if [[ -n ${WAIT_PID:-} ]]; then
  echo "queued $(date -u +%FT%TZ) behind pid $WAIT_PID" >> $OUT/times.txt
  while kill -0 $WAIT_PID 2>/dev/null; do sleep 30; done
fi
( while true; do echo "$(date -u +%FT%TZ) $(sysctl -n vm.loadavg)"; sleep 15; done >> $OUT/loadavg.txt ) &
L=$!
trap 'kill $L 2>/dev/null' EXIT
arm() {  # name agent-id
  echo "$1 start $(date -u +%FT%TZ)" >> $OUT/times.txt
  $PY -m arena.run --challenger $2 --benchmark v1-search --engine local --workers $WORKERS \
    --matches $MATCHES --seed $SEED --timeout 10 --results-jsonl $OUT/$1.jsonl > $OUT/$1.out 2>&1
  local s=$?
  echo "$1 end $(date -u +%FT%TZ) exit $s" >> $OUT/times.txt
  return $s
}
arm arceus v2-pokechamp && arm arceuscpu v2-pokechamp-cpu || exit 1
$PY $OUT/analyse.py $OUT > $OUT/analysis.out 2>&1
