#!/bin/bash
# The five dry runs the README quotes (no paid call; Anthropic's count_tokens is free). Run from the repo root.
cd "$(dirname "$0")/../.." && export PYTHONPATH=$PWD LANGFUSE_HOST=
D=results/pokechamp-leaf-diagnostic-2026-11-20
while read -r model provider pin pout; do
  .venv/bin/python $D/score_models.py --model "$model" --provider "$provider" --price-in "$pin" --price-out "$pout" --dry-run
done <<LIST
claude-haiku-5-5 anthropic 0.10 0.50
claude-sonnet-5-5 anthropic 2 10
claude-opus-5-5 anthropic 4 20
deepseek-flash deepseek 0.15 0.60
deepseek-v4-pro deepseek 0.66 1.98
LIST
