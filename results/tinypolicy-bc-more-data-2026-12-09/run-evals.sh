cd /Users/aryamantepal/Documents/pokemon-stockfish && source .venv/bin/activate
export LANGFUSE_HOST= PYTHONPATH=.
R=results/tinypolicy-bc-more-data-2026-12-09
uptime > $R/load-start.txt
for m in A B best; do
  case $m in A) C=checkpoints/tinypolicy-more-A/best.pt;; B) C=checkpoints/tinypolicy-more-B/best.pt;; best) C=checkpoints/tinypolicy-full-bc/best.pt;; esac
  uptime > $R/load-before-$m.txt
  TINYPOLICY_CHECKPOINT=$C python -m arena.run --challenger agents/tinypolicy/agent.py --benchmark v1-search --matches 500 --engine local --workers 4 --seed 173000 --results-jsonl $R/$m-vs-mewtwo.jsonl > $R/$m-vs-mewtwo.out 2>&1
done
uptime > $R/load-end.txt
echo ALLDONE > $R/evals.done
