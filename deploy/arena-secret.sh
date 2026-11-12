#!/usr/bin/env bash
# Creates or replaces the shared secret of a remote agent on the Arena server, and
# prints it once for the agent's machine. Run as root on the server:
#
#   sudo deploy/arena-secret.sh PokeChamp
#
# The secret goes to /etc/arena/secrets.env (root-owned, mode 600, outside the repo) as
# ARENA_SECRET_POKECHAMP=..., which showdown.service loads. Restart showdown to use it:
# sudo systemctl restart showdown. Put the printed line in .env.local on the agent's
# machine. Nothing here is committed or logged.
set -euo pipefail
[ $# -eq 1 ] || { echo "usage: sudo deploy/arena-secret.sh AgentName" >&2; exit 1; }
[ "$(id -u)" -eq 0 ] || { echo "run as root (sudo)" >&2; exit 1; }
name="$1"
[[ "$name" =~ ^[A-Za-z][A-Za-z0-9]{0,17}$ ]] || { echo "AgentName must be 1-18 letters or digits" >&2; exit 1; }
var="ARENA_SECRET_$(echo "$name" | tr '[:lower:]' '[:upper:]')"
file=/etc/arena/secrets.env
install -d -m 700 -o root -g root /etc/arena
[ -e "$file" ] || install -m 600 -o root -g root /dev/null "$file"
secret="$(openssl rand -hex 32)"
tmp="$(mktemp /etc/arena/.secrets.XXXXXX)"
trap 'rm -f "$tmp"' EXIT
chmod 600 "$tmp"
grep -v "^${var}=" "$file" > "$tmp" || true
echo "${var}=${secret}" >> "$tmp"
mv "$tmp" "$file"
trap - EXIT
echo "Set in $file. Restart showdown to load it (sudo systemctl restart showdown)."
echo "Put this line in .env.local on the agent's machine:"
echo "${var}=${secret}"
