#!/usr/bin/env bash
# Copies this checkout's last commit to the Arena server and (re)installs it there.
# Only committed, tracked files go: no local secrets, scratch files or work in progress.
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

[ -z "$(git -C "$ROOT" status --porcelain)" ] || echo "Note: uncommitted changes are not deployed." >&2
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
chmod 755 "$STAGE"  # rsync copies it onto /opt/arena, which Caddy must be able to read
git -C "$ROOT" archive HEAD | tar -x -C "$STAGE"

# The excluded dirs are built on the server; --delete must leave them alone
rsync -rlptz --delete --rsync-path="sudo rsync" -e "$SSH" \
  --exclude /.venv --exclude /.showdown --exclude /.showdown-client \
  "$STAGE/" "$HOST:/opt/arena/"
$SSH "$HOST" sudo bash /opt/arena/deploy/install.sh
