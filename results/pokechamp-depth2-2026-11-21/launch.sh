#!/bin/zsh
# Free ($0, no LLM): depth-2 k=3, depth-2 k=2 and the depth-1 control, 150 battles each vs Mewtwo, side by side.
cd /Users/aryamantepal/Documents/pokemon-stockfish/.claude/worktrees/agent-a5065f933ff8d5aa3
D=results/pokechamp-depth2-2026-11-21
echo "start $(date)"
$D/run.sh 2 3 8 2 150 $D/d2-k3.jsonl > $D/d2-k3.out 2>&1 &
$D/run.sh 2 2 8 2 150 $D/d2-k2.jsonl > $D/d2-k2.out 2>&1 &
$D/run.sh 1 3 8 2 150 $D/d1-control.jsonl > $D/d1-control.out 2>&1 &
wait
echo "done $(date)"
