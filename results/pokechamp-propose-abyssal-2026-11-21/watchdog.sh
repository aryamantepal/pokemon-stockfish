#!/bin/zsh
# Stops the propose-vs-Abyssal run once DeepSeek spend reaches $0.33 (cap $0.35), so no battle runs out of budget mid-way.
cd /Users/aryamantepal/Documents/pokemon-stockfish/results/pokechamp-propose-abyssal-2026-11-21
B=$(find llm-propose -name "*budget*json" | head -1)
until grep -q "^done" run.log; do
  u=$(python3 -c "import json;print(json.load(open('$B'))['usd'])")
  if python3 -c "import sys;sys.exit(0 if $u>=0.33 else 1)"; then
    echo "stopping at \$$u $(date)"; pkill -f "run_vs_arena.py --opponent ProposeAby"; pkill -f "username ProposeAby"; break
  fi
  sleep 20
done
echo "final $(cat $B)"
