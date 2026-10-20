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

# The code stays root-owned: the internet-facing services (user arena) can write
# only their own checkouts, venv and home (npm/pip caches), never what root installs
id arena >/dev/null 2>&1 || useradd --system --home-dir /var/lib/arena --shell /usr/sbin/nologin arena
install -d -o arena -g arena /var/lib/arena
# Battle results, served publicly at /results/: kept apart from the service user's home
install -d /srv/arena
install -d -o arena -g arena /srv/arena/results
chown root:root /opt/arena
find /opt/arena -mindepth 1 -maxdepth 1 ! -name .venv ! -name .showdown ! -name .showdown-client -exec chown -R root:root {} +
for d in .venv .showdown .showdown-client; do install -d -o arena -g arena "$d"; done
as_arena() { sudo -u arena HOME=/var/lib/arena "$@"; }

as_arena python3 -m venv .venv
as_arena .venv/bin/pip install --quiet -r requirements.txt
as_arena scripts/setup_showdown.sh
as_arena cp deploy/showdown-config.js .showdown/config/config.js
as_arena cp deploy/arena-guard.js .showdown/config/arena-guard.js
as_arena scripts/setup_showdown_client.sh

cp deploy/Caddyfile /etc/caddy/Caddyfile
# Cloudflare's current addresses: Caddy trusts their CF-Connecting-IP header only from these
CF_IPS="$(curl -fsS https://www.cloudflare.com/ips-v4) $(curl -fsS https://www.cloudflare.com/ips-v6)"
echo "trusted_proxies static $(echo $CF_IPS)" > /etc/caddy/cloudflare-ips
cp deploy/showdown.service 'deploy/arena-bot@.service' /etc/systemd/system/
systemctl daemon-reload
systemctl enable showdown
systemctl restart showdown
source deploy/arena.env
for unit in /etc/systemd/system/multi-user.target.wants/arena-bot@*.service; do
  [ -e "$unit" ] || continue
  bot="${unit##*@}"; bot="${bot%.service}"
  [[ " $ARENA_BOTS " == *" $bot "* ]] || systemctl disable --now "arena-bot@$bot"
done
for bot in $ARENA_BOTS; do
  systemctl enable "arena-bot@$bot"
  systemctl restart "arena-bot@$bot"
done
systemctl reload-or-restart caddy

curl -fsS --retry 5 --retry-connrefused -o /dev/null http://127.0.0.1/ && echo "Arena is up (public: through Cloudflare only, see deploy/firewall.sh)."
