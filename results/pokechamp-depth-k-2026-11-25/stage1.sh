#!/bin/zsh
# Stage 1: k at depth 2. k = 3 and k = 4 side by side with the k = 2 reference, 200 battles each.
cd "$(dirname "$0")"
echo "start $(date)"
./run.sh s1-d2k2 2 2 200 &
./run.sh s1-d2k3 2 3 200 &
./run.sh s1-d2k4 2 4 200 &
wait
echo "done $(date)"
