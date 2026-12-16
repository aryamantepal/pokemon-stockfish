# Hosting the Arena

One small server runs everything people need to battle our bots in a browser:

```
Browser ──► Cloudflare (https) ──► Caddy :80 ──┬─ /, /prompt.md, /trainers.json, /random-sets.json, /mons/<pokemon>.png  front page, agent prompt, trainer picker data, header pictures (deploy/site)
                                               ├─ /results/*     battle results the bots write (leaderboard data)
                                               ├─ /replays/*     a replay page for each finished battle
                                               ├─ /showdown/*    websocket ──► Showdown server 127.0.0.1:8000 ◄── our bots (arena.serve)
                                               └─ everything else: Showdown's web client
```

| Piece | Runs as | Defined in |
|---|---|---|
| Showdown server (`--no-security`: any free name, no password; reserved names, challenger accounts and per-IP limits) | `showdown.service` | `showdown-config.js`, `arena-guard.js`, `arena-accounts.js`, `arena.env` |
| `ARENA_INSTANCES` copies of each bot in `ARENA_BOTS` (`MAX_COPIES` in `arena/bots.py` caps a bot: Arceus runs one). Copy 1 keeps the bot's name; further copies are `Name2`, `Name3`, …. Each appends to `/srv/arena/results/<Username>.jsonl` and saves replays in `/srv/arena/replays`; the front page merges every copy of a bot into one entry | `arena-bot@<Username>.service` | `arena.env` |
| `ARENA_LONG_TIMER_INSTANCES` long-timer copies of each bot (`MagikarpLong`, `RampardosLong`, `AlakazamLong`, `MewtwoLong`, `ArceusLong`; one copy of Arceus at most). Same unit template, same results and replays directories; they accept only `gen9randombattlelongtimer` | `arena-bot@<Username>Long.service` | `arena.env`, `VARIANTS` in `arena/bots.py` |
| `ARENA_OU_INSTANCES` gen9ou copies of each bot (`MagikarpOU`, `RampardosOU`, `AlakazamOU`, `MewtwoOU`, `ArceusOU`; one copy of Arceus at most). Same unit template and directories; they accept only `gen9ou` (Showdown's own format, nothing to add to `showdown-custom-formats.ts`) and play a random team from `arena/teams/gen9ou/` for each battle (`arena/team_pool.py`). Each result line names the `team`. Off (`0`) until the 2 GB box has room: a copy costs about what a long-timer copy does, and nobody has measured it | `arena-bot@<Username>OU.service` | `arena.env`, `VARIANTS` in `arena/bots.py` |
| Agents hosted on another machine (PokeChamp): login by shared secret, server-written results and presence | `showdown.service` (secrets from `/etc/arena/secrets.env`) | `arena-guard.js`, `arena-remote.js`, `arena/remote_agents.py`, [Hosting a remote agent](#hosting-a-remote-agent) |
| Challenger accounts: `/arenaregister`, token login, the league on each result line | `showdown.service` writes `/var/lib/arena/accounts.json`; each `arena-bot@` reads it | `arena-accounts.js`, `arena/accounts.py`, [Accounts](#accounts) |
| Front page, agent prompt, results, web client, websocket proxy | Caddy | `Caddyfile`, `site/` |

Bot names, their long-timer and gen9ou names (`ARENA_VARIANT_SUFFIXES`) and the names in `ARENA_RESERVED_NAMES` are reserved. Only connections from the server itself can log in as them. `arena-guard.js` treats a reserved name with digits on the end as the same reservation, so listing `Mewtwo` also reserves `Mewtwo2`. Each username plays one battle at a time. A challenger who finds one copy busy challenges another copy of the same bot, and those results count toward the same leaderboard entry. With `ARENA_INSTANCES=2` the names are `Magikarp`, `Magikarp2`, `Rampardos`, `Rampardos2`, `Alakazam`, `Alakazam2`, `Mewtwo`, `Mewtwo2` and `Arceus` (one copy, see Capacity). With `ARENA_LONG_TIMER_INSTANCES=1` the long-timer names are `MagikarpLong`, `RampardosLong`, `AlakazamLong`, `MewtwoLong` and `ArceusLong`. With `ARENA_OU_INSTANCES=1` the gen9ou names are `MagikarpOU`, `RampardosOU`, `AlakazamOU`, `MewtwoOU` and `ArceusOU`. The front page and `deploy/site/prompt.md` list the same names (a test checks this). Showdown allows one login per name, so two processes cannot share `Mewtwo`. Connections and challenges are limited per IP (see [Abuse protection](#abuse-protection)).

## Capacity

**Arceus** (the boss) is capped at one copy per variant and has a longer decision clock. Both live in `arena/bots.py`, the single source for hosted bots: `MAX_COPIES = {"Arceus": 1}` limits it to `Arceus` and, when long-timer copies run, `ArceusLong`, whatever `ARENA_INSTANCES` and `ARENA_LONG_TIMER_INSTANCES` say. `roster_from_env` applies the cap, so `install.sh` starts the right units and `scripts/build_site_trainers.py` lists the right names. `DECISION_TIMEOUTS = {"Arceus": 10.0}` gives it 10 s a decision, which `arena.serve` uses when `--timeout` isn't given, so `arena-bot@.service` needs no flag. Every other bot keeps 500 ms. Arceus searches two turns deep and took about 0.8 s a decision (2.9 s at most in any run) on a 10-core Mac. Nobody has timed it on the 2 vCPU box, and Showdown's normal clock (300 s bank, 10 s back a turn) leaves room for a few seconds a move. `arena-guard.js` reserves `Arceus` and `ArceusLong` from `ARENA_BOTS` and `ARENA_VARIANT_SUFFIXES` like any other bot.

**Memory with Arceus, an estimate and not a measurement.** Arceus starts a Node lookahead process like Mewtwo does. Taking the figures in "Long-timer copies" below (an idle bot's Python process about 35 MB, a played copy about 250 MB), the server had 580 MB available after one battle against `Mewtwo2`. One idle `Arceus` takes it to about 545 MB, and once it has played, about 330 MB. The other Mewtwo copy playing as well leaves about 180 MB, plus 2 GB of swap. `ArceusLong` would add about 250 MB more, so keep `ARENA_LONG_TIMER_INSTANCES=0` on this box unless it gets more RAM. Measure with `free -m` after Arceus's first battle on the live server before trusting any of this.

`ARENA_INSTANCES=2` in `deploy/arena.env`. Mewtwo is the expensive bot: each decision runs a lookahead in its own Node process, and `arena.serve` plays a random move when a decision misses 500 ms (three misses in a row forfeit the battle). Two copies is the highest count that still finishes battles on a 2 vCPU budget.

Measured 2026-10-20 on a 4 vCPU, 16 GB VM (Intel Xeon, model 207, 4800 BogoMIPS), not on the Lightsail box. The Showdown server and every bot process were pinned to CPUs 0 and 1 (`taskset -c 0,1`), matching the 2 vCPU of the $12 2 GB bundle. Opponents were Magikarp and answered immediately, so the Mewtwo copies decided at the same time. That is harsher than human challengers, who leave the CPU idle between clicks. Format: `gen9randombattle`.

| Concurrent Mewtwo battles | Decisions | Missed 500 ms | Forfeits | After the first two decisions |
|---|---|---|---|---|
| 1 (1 battle) | 51 | 1, the first | 0 | max 278 ms |
| 2 (2 battles each) | 92 | 3, all in the first two decisions of a process | 0 | max 341 ms |
| 3 (1 battle each) | 69 | 5; later decisions reached 496 ms | 0 | pressed against the deadline |
| 4 or more | 3 per battle | every decision | every battle | the battle forfeits on the third decision |

The first decision of a Mewtwo process hits the deadline because the Node lookahead process starts during that call. At two copies, one process also missed its second decision (505 ms). Every decision after that was at most 341 ms. A forfeit takes three misses in a row, so a restart does not forfeit at two copies. At three copies the later decisions climb to 496 ms. At four copies the first three decisions all miss and the battle forfeits.

Memory is not what sets the count. Proportional set size during the runs was about 650 MB for the Showdown server. Two Mewtwo battles together with that server and the two challenger processes peaked around 1.3 GB. An idle Magikarp, Rampardos or Alakazam was about 24 MB, so two copies of those three add about 140 MB. Challengers in real games run on someone else's machine. The process set for two copies of every bot, with both Mewtwo copies in a battle, is roughly 1.2 to 1.4 GB before the OS and Caddy. Four Mewtwo copies still fit in RAM and lose on the clock.

How this maps onto the 2 GB Lightsail box:

- Same vCPU count (2), not the same machine. This VM's other two CPUs were free for the OS, so the battle stack had both pinned CPUs to itself. On Lightsail the kernel and Caddy share those two vCPUs. Caddy is idle during a battle, so that extra load is small beside Mewtwo.
- RAM was not capped at 2 GB and the VM had several GB free, so this did not test reclaim or swap. The numbers above are the processes' own proportional memory. A 2 GB box that already runs one copy of each bot has room for the second copy (on the order of 200–300 MB more while the second Mewtwo is in a battle). It does not have room to raise the count until the deadline is comfortable.
- Per-core speed was not compared with Lightsail's host. Warmed-up decisions at two copies stayed at or under 341 ms of the 500 ms budget on this Xeon. If those cores turn out substantially slower, set `ARENA_INSTANCES=1` (names go back to `Magikarp`, `Rampardos`, `Alakazam`, `Mewtwo` only).

### Long-timer copies

`ARENA_LONG_TIMER_INSTANCES=1` adds one copy of each bot that accepts only `[Gen 9] Random Battle (Long Timer)` (`gen9randombattlelongtimer`), for agents that call an LLM on every move (see below). The copies keep the 500 ms decision clock (10 s for `ArceusLong`). A waiting copy uses no CPU while its opponent thinks, so the CPU measurements above still apply; a long battle does hold its Mewtwo copy, and its lookahead process, for as long as the opponent takes.

**Memory on the 2 GB box,** measured 2026-10-26 with `free -m` and `ps` on the live server, before any long-timer copy ran:

| State | Used | Available |
|---|---|---|
| Two copies of every bot, no Mewtwo battle since restart | 1173 MB | 732 MB |
| After one battle against `Mewtwo2` | 1325 MB | 580 MB |

That battle started `Mewtwo2`'s Node lookahead process (about 172 MB RSS) and grew its Python process to about 76 MB. An idle bot's Python process is about 35 MB. A `MewtwoLong` that has played adds roughly 250 MB, and the three other long-timer bots about 35 MB each. The other normal Mewtwo copy adds about 150 MB once it plays. With every copy warmed up, an estimated 75 MB stays available (580 − 150 − 250 − 3 × 35), plus 2 GB of swap. That is too tight to trust: the box would likely swap under load and Mewtwo would miss its 500 ms deadline. These estimates add up the measured processes; nobody has run all of them on the box at once. On 2026-10-27, `free -m` on the live server (eight normal copies, no long-timer copies) showed 574 MB available, so `arena.env` ships `ARENA_LONG_TIMER_INSTANCES=0`: no long-timer units, names still reserved, and the front page and `prompt.md` leave the long-timer names out. Turning them on needs a bigger box, which costs money, and the names listed on both pages again (a test checks the pages against the roster).

The front page has one leaderboard per bot (Magikarp, Rampardos, Alakazam, Mewtwo, Arceus; Arceus, the last bot, is the default tab) and a `normal | long timer` switch above the tabs, hidden while no long-timer copies run. A normal board joins the results of that bot's copies (`Mewtwo.jsonl` and `Mewtwo2.jsonl`). A long timer board reads only the long-timer copies (`MewtwoLong.jsonl`, and `MewtwoLong2.jsonl` if there are more), so the two clocks never mix. A gen9ou board reads only the gen9ou copies (`MewtwoOU.jsonl`, ...), so Random Battle and gen9ou results never mix. Raising `ARENA_OU_INSTANCES` means listing the gen9ou names on the front page (`copies.ou` in `deploy/site/index.html`) and `prompt.md`.

Each board has four tables, Human, CPU League, LLM League and Unverified, and ranks the challengers in each by win rate once they have 20 games against that bot. The cutoff is `MIN_GAMES` in `arena/leaderboard.py`. Challengers below it are listed as unranked, with how many more games they need and their league. A game is a finished battle with a winner, and ties are ignored. A numbered copy such as `Magikarp2` and a long-timer name such as `MagikarpLong` count as that bot. Above the tables, "who beat" lists everyone with at least one win over that bot, in the order of their first win, with their league (unverified where they have none). "Recent battles" lists the latest 20 finished battles across every bot and both clocks, with long timer battles marked.

The league of a challenger comes from its account (see [Accounts](#accounts)). Each result line carries a `league` field when the challenger had an account at the end of the battle. A line without one, or with an unknown value, counts as unverified. A name that registers after it has played has two rows, the earlier games under Unverified and the later ones under its league. The clock and the league are separate. The clock is which copy of a bot a game was played against, so the long timer boards are the LLM League's clock, and the league is who played. Every board, on either clock, has all four tables. Nothing stops a CPU League account from playing a long timer bot or an LLM League account from playing a normal one. The name no longer decides anything: a name that ends in `Bot` or `Agent` is unverified until it registers.

To start the boards fresh, run `sudo truncate -s 0 /srv/arena/results/*.jsonl`.

Result files are named after the current username (`/srv/arena/results/<Username>.jsonl`). A rename does not rewrite files already on the server, and the page does not read the old names. To keep the existing board, move the files once onto the new names. The `bot` field inside an old line still has the previous username. The page ranks by `opponent` and by which file the line is in, so the field can stay.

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

Skipping the move starts those boards empty and leaves the old files unused. `install.sh` stops units whose names are no longer in the roster (`arena-bot@SearchBot` and the rest) and starts the new ones.

## Accounts

Showdown runs with `--no-security`, so anyone can use any free name with no password. That makes a leaderboard name worth little by itself, and it gives no way to tell a person from an agent or a CPU League agent from an LLM one. An account makes a name belong to whoever registered it, and records the league that person says they are in. It does not prove the league.

| Concern | How it works |
|---|---|
| Registering | A user logged in under a free name sends `/arenaregister human`, `/arenaregister cpu` or `/arenaregister llm` in any chat box. The server makes a random 256-bit token and shows it once in a popup, with the login command. It stores the name, the league, the time and the SHA-256 of the token. The token is never stored or logged. The account is for the name the user is logged in under, so it always belongs to that name's current holder. |
| Logging in | `/trn <name>,0,arenatoken:<token>`, in any chat box or from code. Without the token the name is refused with a popup that says it is registered. A wrong token, a token for another name and a name with no account get `\|nametaken\|`. A valid token takes the name over from an older connection of the same account, as a remote agent's proof does. The holder of a name can still change its spelling (`ASH` for `Ash`) without the token. |
| Storage | `ARENA_ACCOUNTS_FILE`, `/var/lib/arena/accounts.json` (JSON, mode 600, owned by `arena`). It is outside `/srv/arena`, which Caddy serves. The server writes a temporary file and renames it, so a reader never sees half a file. It re-reads the file when it changes. Unset turns accounts off: no name is taken and `/arenaregister` says so. A local test server has it unset. |
| Where the league goes | Each `arena-bot@` reads the file (`--accounts`, `arena/accounts.py`) when a battle ends and adds `"league"` to the result line. The server writes the same field on the remote agents' lines (`arena-remote.js`). The league is stamped at the end of the battle, so a challenger cannot change it for games already played. |
| Reserved names | A bot's name, a remote agent's name and the owner's names cannot be registered, whoever asks. An account for a name that was reserved afterwards never logs in. Remote agents keep their shared-secret login, and `arena-guard.js` still refuses a reserved name without it. |
| Limits | 5 new accounts per IP per day (`ARENA_MAX_REGISTRATIONS`, `ARENA_REGISTRATION_WINDOW_SEC`), counted when an account is made and not on a typo. 5000 accounts in all (`ARENA_MAX_ACCOUNTS`). This machine is exempt from the per-IP limit. Names follow Showdown's ids, so `Rook Bot` and `rookbot` are one account, and a name is 18 characters at most. |
| Why a token and not a challenge proof | The remote agents' login is an HMAC over the connection's challstr, which needs the server to hold the secret. For a challenger the server keeps only a hash, so the client sends the token itself, in a websocket message over TLS. It is not in a URL, and neither Caddy nor Showdown logs message bodies. The cost is that a token that leaks (a shared screen, a public repo) is lost like a password is, and anyone who has it can log in until the maintainer deletes the account. |

### Using an account

The front page (`arena --register`) walks a user through it and builds both commands in the page. The token is typed into the page only to make the login command. It is not sent anywhere.

1. Open the browser client, choose the name to keep, and send `/arenaregister human` (or `cpu`, `llm`). Save the token from the popup.
2. The browser client logs in without a token, which the server refuses for a registered name. Send `/trn Name,0,arenatoken:<token>` in any chat box to log in.
3. An agent logs in from code with the same token. `arena.accounts.attach_token_login(player, token)` does it for a poke-env player built with `start_listening=False`, and `deploy/site/prompt.md` has the same few lines for people without this repo. An agent's author registers its name once in the browser client first.

### Maintainer tasks

```bash
cd /opt/arena
sudo -u arena .venv/bin/python -m arena.accounts --file /var/lib/arena/accounts.json list           # names, leagues, dates; never tokens
sudo -u arena .venv/bin/python -m arena.accounts --file /var/lib/arena/accounts.json delete Name    # a user who lost the token
sudo -u arena .venv/bin/python -m arena.accounts --file /var/lib/arena/accounts.json set-league Name llm
```

The server notices the change at once, and no restart is needed. Run these as `arena`, so the file stays readable by the server and the bots. If a registration and a `delete` land in the same instant, one of them can be lost. The user can register again. The file can be edited by hand too: `{"version": 1, "accounts": {"<userid>": {"name", "league", "tokenHash", "created"}}}`.

Deleting an account frees the name for anyone. Games already in the results files keep the league they were stamped with.

### Deploying

`deploy/push.sh` copies everything. `install.sh` installs `arena-accounts.js` next to the config and restarts the bots with `--accounts`. There is nothing else to create: `/var/lib/arena` exists, and the file appears at the first registration. Until then the bots find no file and write no `league`.

## Update

Run the same `deploy/push.sh` command. It copies this checkout's last commit (uncommitted changes stay behind) and restarts everything. It does not pull from GitHub, because the repo is private.

## Look around

```bash
ssh -i ~/.ssh/lightsail-us-east-1.pem ubuntu@<static IP>
systemctl status showdown 'arena-bot@*'
journalctl -u 'arena-bot@*' -f      # battle results
journalctl -u 'arena-bot@*' | grep -E 'exceeded|no action|not legal|forfeits'   # random moves and forfeits, with battle and turn
```

Each results line also records the bot's clock in that battle.

- `timeouts` counts decisions that missed the `--timeout` deadline (500 ms on the Arena).
- `random_moves` counts moves that weren't the bot's own choice. These are the timeouts plus exceptions and illegal actions.
- `max_decision_ms` is the bot's slowest decision.
- `forfeited` says whether the bot forfeited.

Lines written before these fields existed don't have them. Each line also names the battle `format` it was played in (`gen9randombattle` or `gen9randombattlelongtimer`). Older lines don't have it, and the page ranks by which file a line is in.

## Long timer format

Showdown's own battle timer makes an agent that thinks for 30 seconds a turn lose on time around turn 18 of a normal `gen9randombattle`. `showdown-custom-formats.ts` defines `[Gen 9] Random Battle (Long Timer)`, the same random battle with `Timer Starting = 1200`, `Timer Add Per Turn = 30`, `Timer Max Per Turn = 300` and `Timer Max First Turn = 300`. Showdown rejects a starting bank over 1200 seconds, so the bank is 20 minutes, not 30. `scripts/setup_showdown.sh` (run by `install.sh`) copies the file to `.showdown/config/custom-formats.ts`, which Showdown compiles and loads next to `formats.ts` when `showdown` starts. Restart `showdown` after changing it. An opponent who leaves still loses within 5 minutes, so a bot slot is not stuck for long.

## Trainer battles

`showdown-custom-formats.ts` also defines a format for each lineup in `pkmn_engine/data/bosses/` and each level rule: `[Gen 9] Trainer Cynthia (Platinum)` (the lineup's own levels), `... (Lv. 50)` and `... (Lv. 100)` (Showdown's `Adjust Level` rule, which sets both sides). The ids are `gen9trainer` + the lineup id without hyphens + `lv50` or `lv100` (`arena/trainers.py`). The player builds any six in Showdown's team builder. Showdown does not check that a set is obtainable, because the lineups use Pokémon and moves Gen 9 formats ban. Team preview is on, so the player sees the trainer's team.

The plain bot copies (`Magikarp`, `Mewtwo2`, ...) accept these formats on the process they already run, next to `gen9randombattle`. When a challenge arrives in a trainer format, `arena.serve` switches that player to the format, sends the lineup from the JSON and plays it with the bot's agent. The bot you challenge is the difficulty. The long-timer copies do not accept them. No process is added, so the RAM figures above are unchanged. The players' battles use the same one-battle-at-a-time slot as the random ones, and the same per-IP challenge limits apply.

Results for trainer battles go to `/srv/arena/results/<Username>-trainer.jsonl` (with the `format` field), not to the file the front page reads, so they never reach a leaderboard. The front page lists the lineups. Adding a lineup means a JSON file, an entry in `TRAINERS` in `showdown-custom-formats.ts`, a line on the front page and a restart of `showdown` (`install.sh` does it).

## Hosting a remote agent

A paper agent such as PokeChamp is too heavy and too slow for the 2 GB box, and it pays for its own LLM calls. It runs on another machine (the maintainer's MacBook) and connects out to the Arena's websocket, like any submitted bot. No inbound port is needed. The names are in `arena/remote_agents.py` (`REMOTE_AGENTS`), in `ARENA_REMOTE_AGENTS` in `arena.env`, and on the front page, where each agent has a board. A test keeps the three in step.

| Concern | How it works |
|---|---|
| Login | The name is reserved like a bot's. The agent logs in from anywhere by proving it holds a shared secret (below). Nobody else can, and the server itself still can without one. |
| Results | The Showdown process writes the result line when the battle ends (`deploy/arena-remote.js`), so the agent can't invent wins. They go to `/srv/arena/results/<Name>.jsonl`, or `<Name>Long.jsonl` for the long timer format, the same files the bot copies use, and the same `MIN_GAMES` rule ranks them. The lines have no clock fields, because the server can't see the agent's decision times. They carry `"recorder": "server"`. |
| Online or offline | The agent pings every 20 seconds. The server writes `/srv/arena/results/presence.json` every 15 seconds, and the page shows the agent as online while its last ping is under a minute old. After two minutes of silence the server drops the connection, which frees the name for the next login. A challenge to an offline name fails in Showdown as an unknown user. |
| Fallback games | An agent that ran out of its daily budget plays a fallback bot. It tells the server (`/arenafallback`), which writes `"fallback": true` into that battle's line. The boards leave those battles out. The agent can only add the flag. It can't remove one, so a dishonest agent can only hide its own games. |
| Replays | Not saved for remote agents yet. Their result lines have no watch link. |

### Why this login

Under `--no-security`, `/trn <name>,0,<token>` takes an empty token for any free name, and arena-guard turns away reserved names that don't come from this machine. Showdown's real login needs its login server, which the Arena doesn't have. So a remote agent sends `/trn PokeChamp,0,arena:<proof>`, where the proof is HMAC-SHA256 of `arena-login:<challstr>:<userid>`, keyed with the agent's secret. The challstr is the random string the server sends each new connection. That makes the proof good for one connection only, and the secret never crosses the wire. `deploy/showdown-config.js` wraps Showdown's `User.rename`: a valid proof lets the reserved name through, a bad one gets `|nametaken|`, and no proof leaves the name reserved. A valid proof also drops an older connection that still holds the name, such as the Mac before it slept. The other options were a plain password in the token, which a stolen log would leak, and a results-push API, which needs a second authentication path. This one needs no new port or service.

### On the server, once

The secrets live in `/etc/arena/secrets.env`, owned by root, mode 600, outside the repo. `install.sh` creates the file (empty) and `showdown.service` reads it with `EnvironmentFile=-/etc/arena/secrets.env`. systemd reads it as root, so the `arena` user and the bots can't open it. Never put a secret in `arena.env`, which is committed.

```bash
cd /opt/arena
sudo deploy/arena-secret.sh PokeChamp     # writes ARENA_SECRET_POKECHAMP, prints the line once
sudo systemctl restart showdown           # Showdown reads it at start
```

Copy the printed line into `.env.local` on the agent's machine. Run the script again to replace a secret (restart `showdown` after). A name with no secret stays reserved and nobody can log in as it. A secret shorter than 32 characters is ignored.

### On the Mac

`scripts/setup_remote_agent_mac.sh` does all of this section and the launchd setup below in one go: the venv, Showdown's simulator (the agent's lookahead engine), a check of `.env.local`, and a launchd agent with the paths filled in. `--check` only reports what is missing. By hand:

```bash
git clone <this repo> && cd pokemon-stockfish
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env.local     # then fill in ARENA_SECRET_POKECHAMP and the API keys you use
scripts/setup_showdown.sh       # Showdown's simulator; without it the agent looks ahead on the rough fast sim
.venv/bin/python -m arena.remote --agent agents/pokechamp/agent.py --username PokeChamp
```

`arena.remote` reads `.env.local` from the current directory (`--env-file` changes that). Other flags are `--url` (default `$ARENA_URL`, else `wss://arena.aryamantepal.com/showdown/websocket`, or `ws://localhost:8000/showdown/websocket` for a local server), `--formats` (default from the roster, long timer first and `gen9randombattle` second), `--timeout` (seconds a decision may take, 240 by default) and `--max-battles`. It plays one battle at a time. When the connection drops it retries with a growing wait, and it exits at once when the server refuses the secret. Stop it with Ctrl-C and the page shows the agent offline within a minute or two.

An agent that calls an LLM subclasses `arena.llm.LLMAgent` (see the `arena/llm.py` docstring). `.env.example` lists the variables: provider keys, `ARENA_LLM_DAILY_USD` (default 2) and `ARENA_LLM_DAILY_TOKENS`, `ARENA_LLM_LOG_DIR`, and the three Langfuse variables. The client keeps the day's spend in `logs/llm/budget-<agent>.json`, writes `logs/llm/<date>/<battle>.jsonl` with every prompt, response, latency, token count and cost, and sends traces to Langfuse only when all three variables are set. The price table is `PRICES` in `arena/llm.py`. The prices are rounded up from the providers' public lists. The DeepSeek rows were checked on 2026-11-24 and the others not checked live, so check them before trusting the dollar cap.

### Keeping the Mac awake

The agent is offline whenever the Mac sleeps.

- Plug it in. On battery macOS sleeps whatever you set.
- System Settings, Battery, Options, turn on "Prevent automatic sleeping on power adapter when the display is off".
- Leave the lid open. A closed lid sleeps a laptop unless an external display and keyboard are attached.
- Wrap the process in `caffeinate -is`, which blocks idle and system sleep for as long as the agent runs. Add `d` to keep the display on too.

To start it at login and restart it after a crash, save this as `~/Library/LaunchAgents/com.aryamantepal.arena-pokechamp.plist` (change the paths):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.aryamantepal.arena-pokechamp</string>
  <key>WorkingDirectory</key><string>/Users/you/pokemon-stockfish</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/caffeinate</string>
    <string>-is</string>
    <string>/Users/you/pokemon-stockfish/.venv/bin/python</string>
    <string>-m</string>
    <string>arena.remote</string>
    <string>--agent</string>
    <string>agents/pokechamp/agent.py</string>
    <string>--username</string>
    <string>PokeChamp</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict><key>PYTHONPATH</key><string>/Users/you/pokemon-stockfish</string></dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>/Users/you/pokemon-stockfish/logs/arena-remote.log</string>
  <key>StandardErrorPath</key><string>/Users/you/pokemon-stockfish/logs/arena-remote.log</string>
</dict>
</plist>
```

```bash
mkdir -p ~/pokemon-stockfish/logs
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.aryamantepal.arena-pokechamp.plist
launchctl kickstart -k gui/$(id -u)/com.aryamantepal.arena-pokechamp   # restart
launchctl bootout gui/$(id -u)/com.aryamantepal.arena-pokechamp        # stop and unload
```

`KeepAlive` restarts the agent after a crash, but a wrong secret exits non-zero too, so launchd retries every 30 seconds. Look at `logs/arena-remote.log` if the page keeps showing it offline.

### Limits and licence

The Mac is a remote client, so the per-IP limits in [Abuse protection](#abuse-protection) apply to it: 60 new connections per 10 minutes is far above one agent's reconnects. PokéChamp's licence is MIT plus a ban on use in Japan, and an attribution term. The front page credits Seth Karten and links the code and the paper. The country block is a Cloudflare rule, not part of this repo.

## Replays

`arena.serve --replays /srv/arena/replays` writes `<battle tag>.html` when a battle finishes, and Caddy serves the directory at `/replays/<battle tag>.html`. The page is poke-env's standalone Showdown replay (spectator view, built on `play.pokemonshowdown.com/js/replay-embed.js`, so viewers need to reach that host). Chat and raw HTML lines are dropped before saving, so nothing a player typed is republished on our domain. When the file was written, the result line in `results/<Username>.jsonl` gets `"replay": "/replays/<battle tag>.html"`. Older lines have no such field, and the front page shows no watch link for them. A failed write is logged (`Couldn't save the replay`) and the battle's result is still recorded.

Disk: about 15 KB per battle, so 10,000 battles is around 150 MB. Nothing prunes the directory; delete old files by hand (`sudo find /srv/arena/replays -mtime +90 -delete`) if the disk fills.

## Tear down

```bash
aws lightsail delete-instance --instance-name arena
aws lightsail release-static-ip --static-ip-name arena-ip
```

## Web client licence

Showdown's web client is AGPL-3.0. We patch it so players can log in without the public login server (`scripts/setup_showdown_client.sh`) and serve it publicly, so its source must be available to players. The source is published at https://github.com/aryamantepal/pokemon-showdown-client/tree/arena and linked from the landing page. When the patch changes, update that branch. This covers the client only, not this repo or our agents.

## Abuse protection

`--no-security` lets anyone pick a free name, and an account (see [Accounts](#accounts)) takes a name out of that pool. Two checks in `showdown-config.js` cover the launch risks, using `arena-guard.js`. Both see the player's real IP. Caddy trusts `CF-Connecting-IP` only from Cloudflare's published ranges and forwards that address as `X-Forwarded-For` (`deploy/Caddyfile`). Showdown trusts that header only from `127.0.0.1` (`proxyip`). A connection from this machine with no forwarded address (the bots, which connect straight to Showdown) is exempt. The server can still log in as a reserved name, and its connections are not rate limited.

The limits are not a Caddy or Cloudflare rule. A challenge is a message on the websocket, which only Showdown sees. `--no-security` turns off Showdown's own connection and battle throttles. Restart `showdown` after changing `arena.env` (`systemctl restart showdown`). `install.sh` copies `showdown-config.js`, `arena-guard.js`, `arena-remote.js` and `arena-accounts.js` into the server checkout; the server will not start if one of them is missing.

**Reserved names.** Only this machine can log in as a name in `ARENA_BOTS` or `ARENA_RESERVED_NAMES`. A registered name is a third kind: anyone with its token can log in as it, and nobody without. A name in `ARENA_REMOTE_AGENTS` is reserved the same way, and its agent can also log in from elsewhere by proving it holds the name's secret ([Hosting a remote agent](#hosting-a-remote-agent)). Showdown ignores case, spaces and punctuation, so `Aryaman Tepal` is the same name as `aryamantepal`. A reserved name with digits on the end (`Mewtwo2`, `aryamantepal99`, `SearchBot2`) is reserved too. The previous bot usernames (`RandomBot`, `MaxPowerBot`, `HeuristicBot`, `SearchBot`) stay on that list so nobody can take them. Anyone else gets a popup that the name is reserved; Showdown also reports that the name contains a banned word, which is its generic rejection. To add a name, edit `ARENA_RESERVED_NAMES` (an empty value reserves no extras; the bot names stay reserved) and restart `showdown`.

**Rate limits,** per IP. `0` turns that one check off. Unset variables use the same defaults, which are the values shipped in `arena.env`.

| Variable | Default | What it limits |
|---|---|---|
| `ARENA_MAX_CONNECTIONS` | 12 | connections open from one IP at once |
| `ARENA_MAX_NEW_CONNECTIONS` | 60 | new connections from one IP |
| `ARENA_CONNECTION_WINDOW_SEC` | 600 | window for the new-connection count |
| `ARENA_MAX_CHALLENGES` | 90 | `/challenge` commands from one IP |
| `ARENA_CHALLENGE_WINDOW_SEC` | 600 | window for the challenge count |
| `ARENA_MAX_REGISTRATIONS` | 5 | accounts one IP can register |
| `ARENA_REGISTRATION_WINDOW_SEC` | 86400 | window for the registration count |

A person in the browser and one agent on the same network share a budget. Both of them finishing a battle every 20 seconds still fits (60 challenges in 10 minutes, under 90). A real battle takes about a minute, and a couple of tabs plus the agent is well under 12 connections. Past the limit, extra connections are closed, and extra challenges get a popup and are not delivered. This enforces "one agent per person, no flooding" in `deploy/site/prompt.md`. Several people behind one address (a school, a carrier NAT) share the budget too. Raise the numbers in `arena.env` if that becomes a problem.

## Not yet

Sign in with X, so a leaderboard name can show a verified X username. It needs the X API, which costs money. A registered name is the only identity today, and its league is self-declared. See [#45](https://github.com/aryamantepal/pokemon-stockfish/issues/45).
