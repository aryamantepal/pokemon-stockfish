#!/bin/zsh
# Free ($0, no LLM): confirmation run, depth-2 top 2 against the depth-1 control, 200 battles each vs Mewtwo, side by side.
cd /Users/aryamantepal/Documents/pokemon-stockfish/.claude/worktrees/agent-a5065f933ff8d5aa3
D=results/pokechamp-depth2-2026-11-21
echo "start $(date)"
$D/run.sh 2 2 8 2 200 $D/confirm-d2-k2.jsonl > $D/confirm-d2-k2.out 2>&1 &
$D/run.sh 1 3 8 2 200 $D/confirm-d1.jsonl > $D/confirm-d1.out 2>&1 &
wait
echo "done $(date)"
