#!/bin/zsh
cd /Users/aryamantepal/Documents/pokemon-stockfish
D=results/pokechamp-leaf-models-2026-11-20
# deepseek-v4-pro at the off-peak cache-miss input and output rates (api-docs.deepseek.com/quick_start/pricing, read 2026-11-20)
# Thinking off: with it on, one leaf call took 64-77 s even at reasoning_effort low, past the 60 s clock
# Cap $4.30: the first try (attempt1/, thinking on) had 44 calls time out, likely billed up to ~$0.63, plus ~$0.03 of manual test calls
export RUN_CAP=4.30
$D/run.sh dsv4pro deepseek deepseek-v4-pro 0.66 1.98 20 '{"thinking": {"type": "disabled"}}' & P=$!
python3 $D/watchdog.py dsv4pro $P offpeak > $D/watchdog-dsv4pro.log 2>&1
wait
echo done
