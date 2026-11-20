#!/bin/zsh
cd /Users/aryamantepal/Documents/pokemon-stockfish
D=results/pokechamp-ablation-2026-11-20
$D/run.sh propose 0.95 50 & P1=$!
$D/run.sh opponent 0.95 50 & P2=$!
$D/run.sh leaf 4.85 50 & P3=$!
python3 $D/watchdog.py propose=$P1 opponent=$P2 leaf=$P3 > $D/watchdog.log 2>&1
wait
echo done
