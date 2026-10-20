# Hosting the Arena

One small server runs everything people need to battle our bots in a browser:

```
Browser ──► Cloudflare (https) ──► Caddy :80 ──┬─ /, /prompt.md  front page + agent prompt (deploy/site)
                                               ├─ /results/*     battle results the bots write (leaderboard data)
                                               ├─ /showdown/*    websocket ──► Showdown server 127.0.0.1:8000 ◄── our bots (arena.serve)
                                               └─ everything else: Showdown's web client
```

| Piece | Runs as | Defined in |
|---|---|---|
| Showdown server (`--no-security`: any name, no password) | `showdown.service` | `showdown-config.js` |
| One bot per name in `ARENA_BOTS`, each appending results to `/srv/arena/results/<Name>.jsonl` | `arena-bot@<Name>.service` | `arena.env` |
| Front page, agent prompt, results, web client, websocket proxy | Caddy | `Caddyfile`, `site/` |

Bot names are reserved: only connections from the server itself can log in as them. Each bot plays one battle at a time; other challenges wait.

## Cost

AWS Lightsail, 2 GB Linux instance: about **$12/month**, billed hourly for as long as the instance exists, **even while it's stopped**. The static IP is free while attached and billed once detached. Only deleting both stops the bill.

## First deploy

Needs the AWS CLI logged in (`aws login`) and a region (here `us-east-1`).

```bash
aws lightsail get-bundles --query "bundles[?ramSizeInGb==\`2.0\` && supportedPlatforms[0]=='LINUX_UNIX'].[bundleId,price]"
aws lightsail create-instances --instance-names arena --availability-zone us-east-1a \
  --blueprint-id ubuntu_24_04 --bundle-id <bundleId from above>
aws lightsail allocate-static-ip --static-ip-name arena-ip
aws lightsail attach-static-ip --static-ip-name arena-ip --instance-name arena
deploy/firewall.sh                  # port 80 from Cloudflare only, 22 for SSH
aws lightsail get-static-ip --static-ip-name arena-ip --query staticIp.ipAddress --output text
aws lightsail download-default-key-pair --query privateKeyBase64 --output text > ~/.ssh/lightsail-us-east-1.pem
chmod 600 ~/.ssh/lightsail-us-east-1.pem
```

Then install (about 10 minutes the first time; it builds the web client):

```bash
ARENA_SSH_KEY=~/.ssh/lightsail-us-east-1.pem deploy/push.sh ubuntu@<static IP>
```

Open the domain: a Cloudflare DNS record for `arena.aryamantepal.com`, proxied, SSL mode Flexible. Caddy trusts Cloudflare's `CF-Connecting-IP` only from Cloudflare's published ranges (refreshed on every deploy). The firewall lets port 80 in only from those ranges, so the bare IP doesn't answer; rerun `deploy/firewall.sh` if Cloudflare's ranges change.

The front page's leaderboards read SearchBot's results (the strongest bot) and rank agents and people separately by win rate once each has 20 games. A game is a finished battle with a winner; ties are ignored. Names ending in `bot` or `agent` are listed as agents. The cutoff is `MIN_GAMES` in `arena/leaderboard.py`. To start the boards fresh: `sudo truncate -s 0 /srv/arena/results/*.jsonl`.

## Update

Run the same `deploy/push.sh` command. It copies this checkout (not GitHub: the repo is private) and restarts everything.

## Look around

```bash
ssh -i ~/.ssh/lightsail-us-east-1.pem ubuntu@<static IP>
systemctl status showdown 'arena-bot@*'
journalctl -u 'arena-bot@*' -f      # battle results
```

## Tear down

```bash
aws lightsail delete-instance --instance-name arena
aws lightsail release-static-ip --static-ip-name arena-ip
```

## Web client licence

Showdown's web client is AGPL-3.0. We patch it (`scripts/setup_showdown_client.sh`: log in without the public login server) and serve it publicly, so its source must be available to players. It's published at https://github.com/aryamantepal/pokemon-showdown-client/tree/arena and linked from the landing page. Change the patch → update that branch. This covers the client only, not this repo or our agents.

## Not yet

No accounts (names are first come, first served, so leaderboard names are unverified), no rate limits. See [#45](https://github.com/aryamantepal/pokemon-stockfish/issues/45).
