#!/bin/bash
# The paid scoring runs approved on 2026-11-21: four models, each under its own cap. Run from the repo root.
export PYTHONPATH=$PWD LANGFUSE_HOST=
D=results/pokechamp-leaf-diagnostic-2026-11-20
PY=.venv/bin/python
# Sonnet 5.5 ignores "reply only with the number" (sonnet-prose-reply.jsonl), so it gets a JSON schema with one integer
SONNET='{"thinking": {"type": "between_tools"}, "output_config": {"format": {"type": "json_schema", "schema": {"type": "object", "properties": {"score": {"type": "integer"}}, "required": ["score"], "additionalProperties": false}}}}'
$PY $D/score_models.py --model claude-haiku-5-5 --provider anthropic --price-in 0.10 --price-out 0.50 --cap-usd 0.20 > $D/run-haiku.out 2>&1 &
$PY $D/score_models.py --model claude-sonnet-5-5 --provider anthropic --price-in 2 --price-out 10 --cap-usd 1.49 --max-tokens 32 --extra-body "$SONNET" > $D/run-sonnet.out 2>&1 &
$PY $D/score_models.py --model deepseek-flash --provider deepseek --price-in 0.15 --price-out 0.60 --cap-usd 0.20 > $D/run-flash.out 2>&1 &
$PY $D/score_models.py --model deepseek-v4-pro --provider deepseek --price-in 0.66 --price-out 1.98 --cap-usd 0.60 > $D/run-v4pro.out 2>&1 &
wait
