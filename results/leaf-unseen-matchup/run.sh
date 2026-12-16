#!/bin/bash
# Treatment arm of the #140 leaf-value experiment: ArceusUnseen against Mewtwo, seed 216600, 500 battles.
# Samples the load average once a minute while it runs.
cd "$(dirname "$0")/../.." || exit 1
D=results/leaf-unseen-matchup
export SHOWDOWN_DIR=/Users/aryamantepal/Documents/pokemon-stockfish/.showdown PYTHONPATH=. LANGFUSE_HOST=
git rev-parse HEAD > $D/commit.txt
(while true; do echo "$(date -u +%FT%TZ) $(sysctl -n vm.loadavg)" >> $D/load-samples.txt; sleep 60; done) &
SAMPLER=$!
/Users/aryamantepal/Documents/pokemon-stockfish/.venv/bin/python -m arena.run --challenger agents/arceus_unseen/agent.py \
  --benchmark v1-search --engine local --seed 216600 --timeout 10 --workers 2 --matches 500 \
  --results-jsonl $D/treatment.jsonl > $D/treatment.out 2>&1
kill $SAMPLER
echo done > $D/treatment.done
