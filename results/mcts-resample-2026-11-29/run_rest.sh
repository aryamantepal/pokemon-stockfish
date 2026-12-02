#!/bin/bash
# The rest of the A/B, after parts a and b were paused (2026-11-30). Free: local Showdown simulator, no network or API calls.
#   1. Part c of both confirm arms, at the same time, topping each up to 200 battles (fresh random seeds).
#   2. The CPU League check: iteration mode, 400 ms budget, against Mewtwo on the 500 ms clock, 200 battles.
# Usage: run_rest.sh <iteration-battles> <decision-battles>
set -u
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
cd "$root"
export LANGFUSE_HOST= ARCEUS_SIM_WORKERS=1

sample() {  # one-minute load average, once a minute, into each folder's load.txt
  while true; do l=$(sysctl -n vm.loadavg | awk '{print $2}'); for d in "$@"; do echo "$l" >> "$d/load.txt"; done; sleep 60; done
}

run() {  # run <folder> <resample> <budget-ms> <benchmark> <timeout-s> <workers> <matches>
  local out=$here/$1
  mkdir -p "$out"
  MCTS_RESAMPLE=$2 MCTS_BUDGET_MS=$3 MCTS_DECISION_LOG="$out/decisions.jsonl" python -m arena.run \
    --challenger agents/mcts_nollm/agent.py --benchmark "$4" --engine local --timeout "$5" --workers "$6" --matches "$7" \
    --results-jsonl "$out/battles.jsonl" > "$out/run.out" 2>&1
}

mkdir -p "$here/confirm-iteration-c" "$here/confirm-decision-c"
sample "$here/confirm-iteration-c" "$here/confirm-decision-c" &
sampler=$!
run confirm-iteration-c iteration 8000 v2-pokechamp 10 4 "$1" &
a=$!
run confirm-decision-c decision 8000 v2-pokechamp 10 4 "$2" &
b=$!
wait $a $b
kill $sampler

mkdir -p "$here/cpu-iteration-vs-mewtwo"
sample "$here/cpu-iteration-vs-mewtwo" &
sampler=$!
run cpu-iteration-vs-mewtwo iteration 400 v1-search 0.5 3 200
kill $sampler
