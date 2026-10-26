# Hosting the Arena

One small server runs everything people need to battle our bots in a browser:

```
Browser ──► Cloudflare (https) ──► Caddy :80 ──┬─ /, /prompt.md  front page + agent prompt (deploy/site)
                                               ├─ /results/*     battle results the bots write (leaderboard data)
                                               ├─ /replays/*     a replay page for each finished battle
                                               ├─ /showdown/*    websocket ──► Showdown server 127.0.0.1:8000 ◄── our bots (arena.serve)
                                               └─ everything else: Showdown's web client
```

| Piece | Runs as | Defined in |
|---|---|---|
| Showdown server (`--no-security`: any name, no password; reserved names and per-IP limits) | `showdown.service` | `showdown-config.js`, `arena-guard.js`, `arena.env` |
| `ARENA_INSTANCES` copies of each bot in `ARENA_BOTS`. Copy 1 keeps the bot's name; further copies are `Name2`, `Name3`, …. Each appends to `/srv/arena/results/<Username>.jsonl` and saves replays in `/srv/arena/replays`; the front page merges every copy of a bot into one entry | `arena-bot@<Username>.service` | `arena.env` |
| Front page, agent prompt, results, web client, websocket proxy | Caddy | `Caddyfile`, `site/` |

Bot names, and the names in `ARENA_RESERVED_NAMES`, are reserved: only connections from the server itself can log in as them. `arena-guard.js` treats a reserved name with digits on the end as the same reservation, so listing `Mewtwo` also reserves `Mewtwo2`. Each username plays one battle at a time. A challenger who finds one copy busy challenges another copy of the same bot; those results count toward the same leaderboard entry. With `ARENA_INSTANCES=2` the names are `Magikarp`, `Magikarp2`, `Rampardos`, `Rampardos2`, `Alakazam`, `Alakazam2`, `Mewtwo` and `Mewtwo2`. The front page and `deploy/site/prompt.md` list the same names (a test checks this). Showdown allows one login per name, so two processes cannot share `Mewtwo`. Connections and challenges are limited per IP (see [Abuse protection](#abuse-protection)).

## Capacity

`ARENA_INSTANCES=2` in `deploy/arena.env`. Mewtwo is the expensive bot: each decision runs a lookahead in its own Node process, and `arena.serve` plays a random move when a decision misses 500 ms (three misses in a row forfeit the battle). Two copies is the highest count that still finishes battles on a 2 vCPU budget.

Measured 2026-10-20 on a 4 vCPU, 16 GB VM (Intel Xeon, model 207, 4800 BogoMIPS), not on the Lightsail box. The Showdown server and every bot process were pinned to CPUs 0 and 1 (`taskset -c 0,1`), matching the 2 vCPU of the $12 2 GB bundle. Opponents were Magikarp and answered immediately, so the Mewtwo copies decided at the same time. That is harsher than human challengers, who leave the CPU idle between clicks. Format: `gen9randombattle`.

| Concurrent Mewtwo battles | Decisions | Missed 500 ms | Forfeits | After the first two decisions |
|---|---|---|---|---|
| 1 (1 battle) | 51 | 1, the first | 0 | max 278 ms |
| 2 (2 battles each) | 92 | 3, all in the first two decisions of a process | 0 | max 341 ms |
| 3 (1 battle each) | 69 | 5; later decisions reached 496 ms | 0 | pressed against the deadline |
| 4 or more | 3 per battle | every decision | every battle | the battle forfeits on the third decision |

The first decision of a Mewtwo process hits the deadline because the Node lookahead process starts during that call. At two copies, one process also missed its second decision (505 ms). Every decision after that was at most 341 ms. A forfeit takes three misses in a row, so a restart does not forfeit at two copies. At three copies the later decisions climb to 496 ms. At four copies the first three decisions all miss and the battle forfeits.

Memory is not what sets the count. Proportional set size during the runs: the Showdown server about 650 MB; two Mewtwo battles together with that server and the two challenger processes peaked around 1.3 GB. An idle Magikarp, Rampardos or Alakazam was about 24 MB, so two copies of those three add about 140 MB. Challengers in real games run on someone else's machine. The process set for two copies of every bot, with both Mewtwo copies in a battle, is roughly 1.2–1.4 GB before the OS and Caddy. Four Mewtwo copies still fit in RAM and lose on the clock.

How this maps onto the 2 GB Lightsail box:

- Same vCPU count (2), not the same machine. This VM's other two CPUs were free for the OS, so the battle stack had both pinned CPUs to itself. On Lightsail the kernel and Caddy share those two vCPUs. Caddy is idle during a battle, so that extra load is small beside Mewtwo.
- RAM was not capped at 2 GB, and the VM had several GB free, so this was not a test of reclaim or swap. The numbers above are the processes' own proportional memory. A 2 GB box that already runs one copy of each bot has room for the second copy (on the order of 200–300 MB more while the second Mewtwo is in a battle). It does not have room to raise the count until the deadline is comfortable.
- Per-core speed was not compared with Lightsail's host. Warmed-up decisions at two copies stayed at or under 341 ms of the 500 ms budget on this Xeon. If those cores turn out substantially slower, set `ARENA_INSTANCES=1` (names go back to `Magikarp`, `Rampardos`, `Alakazam`, `Mewtwo` only).

Changing the count means editing `ARENA_INSTANCES` and the names on the front page and in `prompt.md` together. `tests/test_bots.py` fails when they disagree.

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

The front page has one leaderboard per bot (Magikarp, Rampardos, Alakazam, Mewtwo; Mewtwo is the default tab). Each reads that bot's copies' results (`Mewtwo.jsonl` and `Mewtwo2.jsonl`), joined into one entry, and ranks agents and people separately by win rate once each has 20 games with that bot. Challengers below the cutoff are listed as unranked, with how many more games they need. "Recent battles" lists the latest 20 finished battles across every bot. A game is a finished battle with a winner; ties are ignored. A name is an agent when its letters and digits end in `bot` or `agent`, or when it is a hosted bot (a numbered copy such as `Magikarp2` counts as that bot). The cutoff is `MIN_GAMES` in `arena/leaderboard.py`. To start the boards fresh: `sudo truncate -s 0 /srv/arena/results/*.jsonl`.

Result files are named after the current username (`/srv/arena/results/<Username>.jsonl`). A rename does not rewrite files already on the server, and the page does not read the old names. To keep the existing board, move them once onto the new names. The `bot` field inside an old line still says the previous username; the page ranks by `opponent` and which file the line is in, so the field can stay.

```bash
cd /srv/arena/results
mv -n RandomBot.jsonl Magikarp.jsonl
mv -n RandomBot2.jsonl Magikarp2.jsonl
mv -n MaxPowerBot.jsonl Rampardos.jsonl
mv -n MaxPowerBot2.jsonl Rampardos2.jsonl
mv -n HeuristicBot.jsonl Alakazam.jsonl
mv -n HeuristicBot2.jsonl Alakazam2.jsonl
mv -n SearchBot.jsonl Mewtwo.jsonl
mv -n SearchBot2.jsonl Mewtwo2.jsonl
```

Skipping the move starts those boards empty; the old files sit unused. `install.sh` stops units whose names are no longer in the roster (`arena-bot@SearchBot` and the rest) and starts the new ones.

## Update

Run the same `deploy/push.sh` command. It copies this checkout (not GitHub: the repo is private) and restarts everything.

## Look around

```bash
ssh -i ~/.ssh/lightsail-us-east-1.pem ubuntu@<static IP>
systemctl status showdown 'arena-bot@*'
journalctl -u 'arena-bot@*' -f      # battle results
journalctl -u 'arena-bot@*' | grep -E 'exceeded|no action|not legal|forfeits'   # random moves and forfeits, with battle and turn
```

Each results line also records the bot's clock in that battle: `timeouts` (decisions that missed the `--timeout` deadline, 500 ms on the Arena), `random_moves` (moves that weren't the bot's own choice: those timeouts plus exceptions and illegal actions), `max_decision_ms` (its slowest decision) and `forfeited`. Lines written before these fields existed don't have them.

## Replays

`arena.serve --replays /srv/arena/replays` writes `<battle tag>.html` when a battle finishes, and Caddy serves the directory at `/replays/<battle tag>.html`. The page is poke-env's standalone Showdown replay (spectator view, built on `play.pokemonshowdown.com/js/replay-embed.js`, so viewers need to reach that host). Chat and raw HTML lines are dropped before saving, so nothing a player typed is republished on our domain. The result line in `results/<Username>.jsonl` gets `"replay": "/replays/<battle tag>.html"` when the file was written; older lines have no such field and the front page shows no watch link for them. A failed write is logged (`Couldn't save the replay`) and the battle's result is still recorded.

Disk: about 15 KB per battle, so 10,000 battles is around 150 MB. Nothing prunes the directory; delete old files by hand (`sudo find /srv/arena/replays -mtime +90 -delete`) if the disk fills.

## Tear down

```bash
aws lightsail delete-instance --instance-name arena
aws lightsail release-static-ip --static-ip-name arena-ip
```

## Web client licence

Showdown's web client is AGPL-3.0. We patch it (`scripts/setup_showdown_client.sh`: log in without the public login server) and serve it publicly, so its source must be available to players. It's published at https://github.com/aryamantepal/pokemon-showdown-client/tree/arena and linked from the landing page. Change the patch → update that branch. This covers the client only, not this repo or our agents.

## Abuse protection

There are no accounts (`--no-security` lets anyone pick a name). Two checks in `showdown-config.js` cover the launch risks, using `arena-guard.js`. Both see the player's real IP. Caddy trusts `CF-Connecting-IP` only from Cloudflare's published ranges and forwards that address as `X-Forwarded-For` (`deploy/Caddyfile`). Showdown trusts that header only from `127.0.0.1` (`proxyip`). A connection from this machine with no forwarded address (the bots, which connect straight to Showdown) is exempt, so the server can still log in as a reserved name and is not rate limited.

The limits are not a Caddy or Cloudflare rule. A challenge is a message on the websocket, which only Showdown sees, and `--no-security` turns off Showdown's own connection and battle throttles. Restart `showdown` after changing `arena.env` (`systemctl restart showdown`). `install.sh` copies `showdown-config.js` and `arena-guard.js` into the server checkout; the server will not start if one of them is missing.

**Reserved names.** `ARENA_BOTS` and `ARENA_RESERVED_NAMES` can be used only from this machine. Showdown ignores case, spaces and punctuation, so `Aryaman Tepal` is the same name as `aryamantepal`. A reserved name with digits on the end (`Mewtwo2`, `aryamantepal99`, `SearchBot2`) is reserved too. The previous bot usernames (`RandomBot`, `MaxPowerBot`, `HeuristicBot`, `SearchBot`) stay on that list so nobody can take them. Anyone else gets a popup that the name is reserved; Showdown also reports that the name contains a banned word, which is its generic rejection. To add a name, edit `ARENA_RESERVED_NAMES` (an empty value reserves no extras; the bot names stay reserved) and restart `showdown`.

**Rate limits,** per IP. `0` turns that one check off. Unset variables use the same defaults, which are the values shipped in `arena.env`.

| Variable | Default | What it limits |
|---|---|---|
| `ARENA_MAX_CONNECTIONS` | 12 | connections open from one IP at once |
| `ARENA_MAX_NEW_CONNECTIONS` | 60 | new connections from one IP |
| `ARENA_CONNECTION_WINDOW_SEC` | 600 | window for the new-connection count |
| `ARENA_MAX_CHALLENGES` | 90 | `/challenge` commands from one IP |
| `ARENA_CHALLENGE_WINDOW_SEC` | 600 | window for the challenge count |

A person in the browser and one agent on the same network share a budget. Both of them finishing a battle every 20 seconds still fits (60 challenges in 10 minutes, under 90); a real battle is about a minute, and a couple of tabs plus the agent is well under 12 connections. Past the limit, extra connections are closed and extra challenges are answered with a popup and not delivered. That is what "one agent per person, no flooding" in `deploy/site/prompt.md` is backed by. Several people behind one address (a school, a carrier NAT) share the budget too; raise the numbers in `arena.env` if that becomes a problem.

## Not yet

No accounts, so a leaderboard name that is not reserved is unverified. See [#45](https://github.com/aryamantepal/pokemon-stockfish/issues/45).
