#!/bin/zsh
# usage: launch.sh <matches> <usd cap>: the tiebreak run and its no-LLM control side by side, plus the watchdog.
cd "$(dirname "$0")/../.."
D=results/pokechamp-tiebreak-opus-2026-11-25
$D/run.sh tiebreak $1 $2 & P1=$!
$D/run.sh control $1 0 & P2=$!
/Users/aryamantepal/Documents/pokemon-stockfish/.venv/bin/python $D/watchdog.py $P1 $2 > $D/watchdog.log 2>&1 &
wait $P1 $P2
echo done
