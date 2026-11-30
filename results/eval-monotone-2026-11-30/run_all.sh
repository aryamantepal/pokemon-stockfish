#!/bin/bash
# The three pairs one after the other; the two arms of each pair run at the same time.
here=$(cd "$(dirname "$0")" && pwd)
# Done (300 each), skipped on the restart:
# "$here/run_pair.sh" mewtwo-vs-alakazam "$here/mewtwo_new.py" "$here/mewtwo_old.py" v0-heuristic 300 0.5
"$here/run_pair.sh" arceus-vs-mewtwo "$here/arceus_new.py" "$here/arceus_old.py" "$here/mewtwo_bench.py" 300 10
"$here/run_pair.sh" arceus-vs-sweeper "$here/arceus_new.py" "$here/arceus_old.py" agents/setup_sweeper/agent.py 200 10
