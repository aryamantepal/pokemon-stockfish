#!/bin/zsh
# Stage 2: depth 3 (top 2 actions; 2 or 1 replies kept) side by side with the depth 2, k = 2 reference, 200 battles each.
# Waits for stage 1 (the depth-k worktree) to finish so the runs don't share the CPU with it.
cd "$(dirname "$0")"
S1=/Users/aryamantepal/Documents/pokemon-stockfish/.claude/worktrees/depth-k/results/pokechamp-depth-k-2026-11-25/stage1.log
until grep -q "^done" $S1; do sleep 60; done
echo "start $(date)"
./run.sh s2-d3r2 3 2 200 POKECHAMP_TOPK_REPLIES=2 &
./run.sh s2-d3r1 3 2 200 POKECHAMP_TOPK_REPLIES=1 &
./run.sh s2-d2k2 2 2 200 POKECHAMP_TOPK_REPLIES=2 &
wait
echo "done $(date)"
