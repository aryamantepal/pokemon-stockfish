#!/bin/zsh
# Attempt 3: the opponent and leaf runs again, for the battles attempt 2 didn't play. Propose finished its 50.
# The total cap leaves out propose's $0.301, which is final.
cd /Users/aryamantepal/Documents/pokemon-stockfish
D=results/pokechamp-ablation-2026-11-20
$D/run.sh opponent 0.95 42 10800 & P2=$!
$D/run.sh leaf 4.85 48 10800 & P3=$!
ABLATION_TOTAL=4.699 python3 $D/watchdog.py opponent=$P2 leaf=$P3 > $D/watchdog.log 2>&1
wait
echo done
