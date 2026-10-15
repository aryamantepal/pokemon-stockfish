#!/usr/bin/env bash
# Copies this checkout to the Arena server and (re)installs it there.
#
#   deploy/push.sh ubuntu@<server IP>
#   ARENA_SSH_KEY=~/.ssh/lightsail.pem deploy/push.sh ubuntu@<server IP>
#
# The repo is private, so the server never pulls from GitHub; it gets this copy.
set -euo pipefail
[ $# -eq 1 ] || { echo "usage: deploy/push.sh user@host" >&2; exit 1; }
HOST="$1"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SSH="ssh ${ARENA_SSH_KEY:+-i $ARENA_SSH_KEY}"

rsync -rlptz --delete --rsync-path="sudo rsync" -e "$SSH" \
  --exclude .git --exclude .venv --exclude .showdown --exclude .showdown-client \
  --exclude __pycache__ --exclude .pytest_cache \
  "$ROOT/" "$HOST:/opt/arena/"
$SSH "$HOST" sudo bash /opt/arena/deploy/install.sh
