#!/bin/zsh
cd /Users/aryamantepal/Documents/pokemon-stockfish
D=results/pokechamp-search-2026-11-20
R=$D/run.sh
A=agents/pokechamp_nollm/agent.py
N=100
wave() {  # $1 = benchmark, $2 = tag
  $R $A 1 1.0 $1 $N $D/A-$2.jsonl > $D/A-$2.out 2>&1 &
  $R $A 8 1.0 $1 $N $D/B8-l1-$2.jsonl > $D/B8-l1-$2.out 2>&1 &
  $R $A 8 0.5 $1 $N $D/B8-l05-$2.jsonl > $D/B8-l05-$2.out 2>&1 &
  wait
}
$R v0-heuristic 1 1.0 v1-search $N $D/control-alakazam-mewtwo.jsonl > $D/control-alakazam-mewtwo.out 2>&1 &
wave v1-search mewtwo
wait
wave v0-heuristic alakazam
echo done
