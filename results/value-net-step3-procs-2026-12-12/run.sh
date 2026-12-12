#!/bin/zsh
# #198 step 3 rerun on #206's runner (each agent decides in a process of its own): ArceusValue and Arceus against
# Mewtwo on step 3's 200 seeds, one arm after the other (step 3 ran them side by side), one worker each, with the
# load average sampled every 15 s during each arm.
# Needs SHOWDOWN_DIR (a built Showdown) and ARCEUS_VALUE_NET (value_net.pt of run 20261211T060558Z, sha256
# d9afee96371df96ca6540bc0593d615422ffb1ae1b5964149e57eea33e55ca0c).
set -u
OUT=${OUT:-results/value-net-step3-procs-2026-12-12}
N=${N:-200}
mkdir -p $OUT
arm() {  # $1 file stem, $2 challenger
  date -u +%Y-%m-%dT%H:%M:%SZ > $OUT/$1-start.txt
  python -m arena.run --challenger $2 --benchmark v1-search --engine local \
    --workers 1 --matches $N --seed 198300 --timeout 10 --results-jsonl $OUT/$1.jsonl > $OUT/$1.out 2>&1 &
  local pid=$!
  while kill -0 $pid 2>/dev/null; do
    echo "$(date -u +%H:%M:%S) $(sysctl -n vm.loadavg)" >> $OUT/$1-loadavg.txt
    sleep 15
  done
  wait $pid
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) exit $?" > $OUT/$1-end.txt
}
arm arceus-value agents/arceus_value/agent.py
arm arceus-plain v2-pokechamp
python -m arena.paired $OUT/arceus-value.jsonl $OUT/arceus-plain.jsonl
