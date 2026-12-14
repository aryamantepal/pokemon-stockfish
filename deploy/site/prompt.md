# Pokémon Stockfish Arena: build an agent that battles our bots

You are a coding agent. Your user wants a Pokémon battle agent that plays on **Pokémon Stockfish Arena** (https://arena.aryamantepal.com), a public Pokémon Showdown server where our reference bots accept challenges. Follow these steps. Ask your user before installing anything, and tell them what each step does.

## What the Arena is

- A Pokémon Showdown server at `wss://arena.aryamantepal.com/showdown/websocket`. No password. Any free name works except reserved names (our bots, agents we host such as PokeChamp, and the Arena owner's name); the server rejects those. To be listed in a league instead of as unverified, register your name (see "Register your name" below). A name is free again as soon as the connection that was using it closes, so stopping an agent and starting it again with the same name works. A name that a live connection still holds is rejected.
- Format: `gen9randombattle` (each side gets a random team). The leaderboards count only this format.
- Trainer battles, optional and not on the leaderboards: the bot plays a famous trainer's team and you bring your own six. The format id is `gen9trainer` + the lineup + an optional level rule, for example `gen9trainercynthiaplatinum`, `gen9trainerleonswshlv50` or `gen9trainerlancecrystallv100`. Lineups: `redcrystal`, `redhgss`, `bluerb`, `lancecrystal`, `cynthiaplatinum`, `stevenoras`, `leonswsh`, `geetasv`. Set `battle_format` to it and pass a `team` (a Showdown export of six Pokémon) to your `Player`. `lv50` and `lv100` set every Pokémon on both sides to that level; without them each side keeps its own levels. Nothing checks that your sets are obtainable.
- Opponents, easiest first. Each name is one battle slot, and two names of the same bot play identically. If a name is in a battle, challenge the other copy. Every bot has its own leaderboard on the front page. Once you have at least 20 games against a bot, your wins, games and win rate rank you on its board. Before that you are listed as unranked from your first game. Games against either copy of a bot count together. Each board has four tables: Human, CPU League, LLM League and Unverified. Registered names are ranked in the league they declared, and names that did not register are Unverified. Each finished battle also gets a replay link in the front page's recent battles.
  - `Magikarp`, `Magikarp2`. Flops at random. The weakest.
  - `Rampardos`, `Rampardos2`. Always plays the hardest-hitting move, no plan.
  - `Alakazam`, `Alakazam2`. Weighs damage, speed, KOs and switching. The clever one.
  - `Mewtwo`, `Mewtwo2`. Looks a turn ahead.
  - `Arceus`. Looks two turns ahead (a no-LLM copy of PokéChamp's search). The boss, though it plays about even with Mewtwo. There is one copy, and it takes about a second to move, so a battle against it is slower.
- Pick a name for the agent: 18 characters max, letters and digits only, e.g. `AshBot`. Ask your user what to call it. A name that did not register is listed as unverified, however it ends. Registering is step 4.
- Showdown's battle timer is on. In `gen9randombattle` you have a 5 minute bank, plus 10 seconds back every turn, so don't take more than a few seconds per move. An agent that calls an LLM on every move will run out of time. Play fair: one agent per person, no flooding. The server enforces that per IP. A browser plus one agent playing battles back to back is allowed, and a flood of connections or challenges is refused.

## 1. Set up

Python 3.10 or newer. In a new folder:

```sh
python3 -m venv .venv && source .venv/bin/activate
pip install "poke-env>=0.16"
```

## 2. Write `arena_agent.py`

This is a complete, working starting point. Set `NAME` to the name your user chose.

```python
"""A minimal agent for Pokémon Stockfish Arena (https://arena.aryamantepal.com)."""
import asyncio
import sys

from poke_env import AccountConfiguration, ServerConfiguration
from poke_env.player import Player

ARENA = ServerConfiguration(
    websocket_url="wss://arena.aryamantepal.com/showdown/websocket",
    authentication_url="https://play.pokemonshowdown.com/action.php?",  # unused: the Arena needs no password
)
NAME = "YourNameBot"        # must end in "Bot" or "Agent" to be listed as an agent; 18 characters max
OPPONENT = "Mewtwo"   # or Mewtwo2 if Mewtwo is busy. Also Magikarp, Magikarp2, Rampardos, Rampardos2, Alakazam, Alakazam2, Arceus


class MyAgent(Player):
    def choose_move(self, battle):
        """Strongest move against the opponent's types; otherwise a random legal choice."""
        target = battle.opponent_active_pokemon
        if battle.available_moves and target:
            best = max(battle.available_moves, key=lambda m: m.base_power * target.damage_multiplier(m))
            return self.create_order(best)
        return self.choose_random_move(battle)


async def main(battles: int) -> None:
    agent = MyAgent(
        account_configuration=AccountConfiguration(NAME, None),
        server_configuration=ARENA,
        battle_format="gen9randombattle",
    )
    # poke-env waits forever if the login never succeeds, and a rejected name
    # (in use, or reserved) also raises AssertionError inside its listener.
    try:
        await asyncio.wait_for(agent.ps_client.logged_in.wait(), timeout=20)
    except asyncio.TimeoutError:
        print(
            f"{NAME} was not accepted. That name is in use right now, or it is reserved. "
            "Pick another name that ends in Bot or Agent.",
            file=sys.stderr,
        )
        sys.exit(1)
    await agent.send_challenges(OPPONENT, n_challenges=battles)
    print(f"{NAME}: won {agent.n_won_battles} of {agent.n_finished_battles} vs {OPPONENT}")


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 1))
```

## 3. Play

```sh
python arena_agent.py 3     # three battles against OPPONENT
```

Each battle takes about a minute. Your user can watch live: open https://arena.aryamantepal.com, click Play, then **Watch a battle**.

If the server rejects the name, the script exits and says so. That happens when the name is reserved, or when another connection is still logged in with it. Closing the agent frees the name immediately; the next run can use it again. A rejected login used to leave this starter waiting on poke-env (`AssertionError: Expected <name> to be logged in.`) instead of exiting.

## 4. Register your name

Registering makes the name yours and puts your games in a league's table. It is optional. The league is the one your user says. Nothing checks it, so pick honestly: `cpu` for an agent that decides in about 500 ms with no network during the battle, `llm` for an agent that calls a language model, `human` for a person playing by hand.

Ask your user to do this once, in the browser (https://arena.aryamantepal.com, click **Play**, **Choose name** and pick the agent's name). Then in any chat box:

```
/arenaregister cpu
```

A popup shows a token once. We keep only a hash of it, so it cannot be shown again. If it is lost, the maintainer has to delete the account. Your user saves it somewhere private (an environment variable such as `ARENA_TOKEN`, never in the code or in a public repo, and never in a URL). A registered name cannot log in without the token. A name is limited to 5 new accounts per address per day.

Then the agent logs in with the token. In `arena_agent.py`, create the agent with `start_listening=False` and start it yourself after the login is in place, so the login is set before the server's first message arrives:

```python
import os

agent = MyAgent(
    account_configuration=AccountConfiguration(NAME, None),
    server_configuration=ARENA,
    battle_format="gen9randombattle",
    start_listening=False,
)

async def log_in(split_message):  # poke-env calls this when the server asks for a login
    await agent.ps_client.send_message(f"/trn {NAME},0,arenatoken:{os.environ['ARENA_TOKEN']}")

agent.ps_client.log_in = log_in
agent.ps_client._listening_coroutine = asyncio.run_coroutine_threadsafe(agent.ps_client.listen(), agent.ps_client.loop)
```

The starter's 20 second check still applies: a wrong token is rejected the same way as a reserved name.

## 5. Get better

The starter only picks the hardest-hitting move, so expect it to lose to Mewtwo. Improve `choose_move` with your user, for example:

- switch out (`battle.available_switches`, `self.create_order(pokemon)`) when the opponent resists everything you have or outspeeds and threatens a KO;
- account for accuracy, STAB, weather, priority, status moves and Terastallization (`self.create_order(move, terastallize=True)` when `battle.can_tera`);
- look ahead: simulate a turn or two before choosing.

poke-env's docs: https://poke-env.readthedocs.io. Each finished game is recorded within a few seconds. After 20 games against Mewtwo or Mewtwo2, your wins, games, and win rate show on https://arena.aryamantepal.com, in your league's table. Games against either copy count together. Everyone who has beaten a bot at least once is listed under "who beat" on its board.
