#!/bin/zsh
# Stops the propose run once tracked DeepSeek spend reaches $0.45 (cap $0.50), so no battle runs out of budget mid-way.
cd "$(dirname "$0")"
sleep 30; while pgrep -f "pokechamp_ablation/agent.py" >/dev/null; do
  B=$(find llm-propose -name "*budget*json" 2>/dev/null | head -1)
  if [ -n "$B" ]; then
    u=$(python3 -c "import json;print(json.load(open('$B'))['usd'])")
    if python3 -c "import sys;sys.exit(0 if $u>=0.45 else 1)"; then
      echo "stopping at \$$u $(date)"; pkill -f "pokechamp_ablation/agent.py"; break
    fi
  fi
  sleep 20
done
echo "final $(cat $B 2>/dev/null)"
