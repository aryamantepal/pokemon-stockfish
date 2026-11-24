#!/bin/zsh
# Free ($0, no LLM): waits for the tiebreak run to finish, then plays N=16 and N=8 (λ=1.0) against Mewtwo side by side.
cd /Users/aryamantepal/Documents/pokemon-stockfish
D=results/pokechamp-samples16-2026-11-21
S=results/pokechamp-search-2026-11-20/run.sh
until grep -q "^done" results/pokechamp-tiebreak-2026-11-21/launch.log; do sleep 60; done
echo "start $(date)"
$S agents/pokechamp_nollm/agent.py 16 1.0 v1-search 150 $D/n16-mewtwo.jsonl > $D/n16-mewtwo.out 2>&1 &
$S agents/pokechamp_nollm/agent.py 8 1.0 v1-search 150 $D/n8-mewtwo.jsonl > $D/n8-mewtwo.out 2>&1 &
wait
echo "done $(date)"
