#!/bin/zsh
# Stage 4: the chosen config (depth 2, k = 2) with 16 sims per pair against 8, 300 battles each, side by side.
cd "$(dirname "$0")"
echo "start $(date)"
./run.sh s4-d2k2-n16 2 2 300 POKECHAMP_TOPK_REPLIES=2 POKECHAMP_SAMPLES=16 &
./run.sh s4-d2k2 2 2 300 POKECHAMP_TOPK_REPLIES=2 &
wait
echo "done $(date)"
