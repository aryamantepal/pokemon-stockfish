#!/bin/zsh
# Free ($0, no LLM). Phase 0 of the LLM League plan: use the long clock without an LLM.
# Side by side, 200 battles each vs Mewtwo, 60 s clock: the best depth-2 config so far (top 2, 2 sims at turn 2)
# against the same with 4 sims at turn 2. (Top 3 with 4 sims took about 5 s a decision, 13 hours for 200 battles; it was stopped after 1, see stopped/.)
cd "$(dirname "$0")/../.."
R=results/pokechamp-depth2-2026-11-21/run.sh
D=results/pokechamp-phase0-2026-11-24
echo "start $(date)"
$R 2 2 8 2 200 $D/d2-k2-s2.jsonl > $D/d2-k2-s2.out 2>&1 &
$R 2 2 8 4 200 $D/d2-k2-s4.jsonl > $D/d2-k2-s4.out 2>&1 &
wait
echo "done $(date)"
