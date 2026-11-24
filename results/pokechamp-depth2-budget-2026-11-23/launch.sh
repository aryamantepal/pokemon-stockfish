#!/bin/zsh
# Free ($0, no LLM): depth 2 (top 2, 400 ms budget) and the depth-1 control, 200 battles each vs Mewtwo, side by side, 0.5 s clock enforced.
cd /Users/aryamantepal/Documents/pokemon-stockfish/.claude/worktrees/agent-a5065f933ff8d5aa3
D=results/pokechamp-depth2-budget-2026-11-23
echo "start $(date)"
$D/run.sh 2 2 400 200 $D/d2-budget400.jsonl $D/d2-budget400-decisions.jsonl > $D/d2-budget400.out 2>&1 &
$D/run.sh 1 3 0 200 $D/d1-control.jsonl $D/d1-control-decisions.jsonl > $D/d1-control.out 2>&1 &
wait
echo "done $(date)"
