#!/bin/zsh
# usage: launch.sh <matches> <usd cap> [tie margin]    NOT RUN YET: the tiebreak run spends real money (Haiku).
# Starts the tiebreak run and the no-LLM control together (same CPU load), and the watchdog on the tiebreak run.
# Wrap it: nohup caffeinate -is results/pokechamp-tiebreak-2026-11-21/launch.sh 50 1.50 > results/pokechamp-tiebreak-2026-11-21/launch.log 2>&1 &
cd /Users/aryamantepal/Documents/pokemon-stockfish
D=results/pokechamp-tiebreak-2026-11-21
$D/run.sh tiebreak $1 $2 $3 & P1=$!
$D/run.sh control $1 0 & P2=$!
python3 $D/watchdog.py $P1 $2 > $D/watchdog.log 2>&1 &
wait $P1 $P2
echo done
