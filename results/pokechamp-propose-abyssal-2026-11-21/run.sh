#!/bin/zsh
# PAID (DeepSeek, capped): the paper's Abyssal bot (sethkarten/pokechamp, MIT, (c) 2025 Seth Karten) challenges
# PokeChamp with DeepSeek proposing our candidates only (N=8, λ=1.0), served by arena.serve. usage: run.sh <usd cap> <battles>
cd /Users/aryamantepal/Documents/pokemon-stockfish
D=results/pokechamp-propose-abyssal-2026-11-21
set -a; source .env.local; set +a
export LANGFUSE_HOST= LANGFUSE_BASE_URL= PYTHONPATH=$PWD
export POKECHAMP_PROVIDER=deepseek POKECHAMP_MODEL=deepseek-chat POKECHAMP_LLM_ROLE=propose POKECHAMP_RUN_TAG=abyssal POKECHAMP_TOTAL_USD=$1
export POKECHAMP_SAMPLES=8 POKECHAMP_LAMBDA=1.0 ARENA_LLM_DAILY_TOKENS=0 ARENA_LLM_LOG_DIR=$D/llm-propose
python -m arena.serve --agent agents/pokechamp_ablation/agent.py --username ProposeAby --timeout 60 --results $D/serve.jsonl > $D/serve.out 2>&1 &
S=$!
sleep 15
(cd ~/Documents/upstream/pokechamp && .venv/bin/python ../run_vs_arena.py --opponent ProposeAby --player_name abyssal \
  --battle_format gen9randombattle --N $2 --log_dir ./battle_log/propose --results /Users/aryamantepal/Documents/pokemon-stockfish/$D/abyssal.jsonl) > $D/abyssal.out 2>&1
kill $S
echo done
