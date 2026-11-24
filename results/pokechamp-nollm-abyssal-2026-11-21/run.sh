#!/bin/zsh
# Free ($0, no LLM): the paper's Abyssal bot (sethkarten/pokechamp, MIT, (c) 2025 Seth Karten) challenges
# pokechamp_nollm (N=8, λ=1.0) served by arena.serve, 100 gen9randombattle battles on local Showdown.
cd /Users/aryamantepal/Documents/pokemon-stockfish
D=results/pokechamp-nollm-abyssal-2026-11-21
export LANGFUSE_HOST= LANGFUSE_BASE_URL= PYTHONPATH=$PWD POKECHAMP_SAMPLES=8 POKECHAMP_LAMBDA=1.0
python -m arena.serve --agent agents/pokechamp_nollm/agent.py --username NoLLMAby --timeout 60 --results $D/serve.jsonl > $D/serve.out 2>&1 &
S=$!
sleep 15
(cd ~/Documents/upstream/pokechamp && .venv/bin/python ../run_vs_arena.py --opponent NoLLMAby --player_name abyssal \
  --battle_format gen9randombattle --N 100 --log_dir ./battle_log/nollm --results $OLDPWD/$D/abyssal.jsonl) > $D/abyssal.out 2>&1
kill $S
echo done
