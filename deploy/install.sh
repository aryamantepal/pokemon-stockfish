#!/usr/bin/env bash
# Installs or updates the hosted Arena on Ubuntu 24.04. Run as root on the server,
# from the repo copy in /opt/arena; deploy/push.sh copies the repo and runs this.
# Safe to re-run.
set -euo pipefail
cd /opt/arena

if ! command -v caddy >/dev/null || ! command -v node >/dev/null; then
  apt-get update
  apt-get install -y curl git gpg python3-venv
  # Showdown needs Node >= 22.18; Ubuntu's own package is older
  curl -fsSL https://deb.nodesource.com/setup_22.x | bash -
  apt-get install -y nodejs
  # Caddy, from its official apt repository
  curl -fsSL https://dl.cloudsmith.io/public/caddy/stable/gpg.key | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -fsSL https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update
  apt-get install -y caddy
fi

# Building the web client can run a 2 GB server out of memory
if [ ! -f /swapfile ]; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

id arena >/dev/null 2>&1 || useradd --system --home-dir /opt/arena --shell /usr/sbin/nologin arena
chown -R arena:arena /opt/arena
as_arena() { sudo -u arena HOME=/opt/arena "$@"; }

as_arena python3 -m venv .venv
as_arena .venv/bin/pip install --quiet -r requirements.txt
as_arena scripts/setup_showdown.sh
as_arena cp deploy/showdown-config.js .showdown/config/config.js
as_arena scripts/setup_showdown_client.sh

cp deploy/Caddyfile /etc/caddy/Caddyfile
cp deploy/showdown.service 'deploy/arena-bot@.service' /etc/systemd/system/
systemctl daemon-reload
systemctl enable showdown
systemctl restart showdown
source deploy/arena.env
for bot in $ARENA_BOTS; do
  systemctl enable "arena-bot@$bot"
  systemctl restart "arena-bot@$bot"
done
systemctl reload-or-restart caddy

echo "Arena is up: http://$(curl -fsS https://checkip.amazonaws.com)/"
