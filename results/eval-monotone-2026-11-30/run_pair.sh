#!/bin/bash
# Runs the new and old arm of one pair at the same time, so machine load hits both equally.
#   run_pair.sh <pair-dir> <new-agent> <old-agent> <benchmark> <matches> <timeout-seconds>
# Free: local Showdown simulator, no network or API calls. Samples the load average once a minute into load.log.
set -u
pair=$1 new=$2 old=$3 bench=$4 matches=$5 timeout=$6
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
out="$here/$pair"
mkdir -p "$out"
cd "$root"
export LANGFUSE_HOST= ARCEUS_SIM_WORKERS=1
(while true; do echo "$(date +%H:%M:%S) $(uptime | sed 's/.*load averages*: //')" >> "$out/load.log"; sleep 60; done) &
sampler=$!
pids=()
for arm in new old; do
  agent=$new; [ $arm = old ] && agent=$old
  EVAL_AB_STEPS="$out/steps-$arm.jsonl" python -m arena.run --challenger "$agent" --benchmark "$bench" --matches "$matches" \
    --engine local --workers 2 --timeout "$timeout" --results-jsonl "$out/$arm.jsonl" > "$out/$arm.out" 2>&1 &
  pids+=($!)
done
wait "${pids[@]}"
kill $sampler 2>/dev/null
echo "$(date +%H:%M:%S) $(uptime | sed 's/.*load averages*: //') done" >> "$out/load.log"
