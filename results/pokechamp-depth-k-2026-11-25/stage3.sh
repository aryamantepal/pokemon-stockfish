#!/bin/zsh
# Stage 3: depth 3 with 1 reply against depth 2, k = 2 (the reference), plus the reference with lambda = 0.5
# (half worst reply, half mean), 300 battles each, side by side.
cd "$(dirname "$0")"
echo "start $(date)"
./run.sh s3-d3r1 3 2 300 POKECHAMP_TOPK_REPLIES=1 &
./run.sh s3-d2k2 2 2 300 POKECHAMP_TOPK_REPLIES=2 &
./run.sh s3-d2k2-lam05 2 2 300 POKECHAMP_TOPK_REPLIES=2 POKECHAMP_LAMBDA=0.5 &
wait
echo "done $(date)"
