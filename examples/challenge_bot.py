"""Challenge a served agent with your own bot, from your own machine.

    pip install poke-env
    python examples/challenge_bot.py --opponent Alakazam --battles 3

Replace ``MyBot.choose_move`` with your agent. On the public Arena, register your name first
(``/arenaregister cpu`` in the browser client, see https://arena.aryamantepal.com) and pass the token
it shows with ``--token`` or ``ARENA_TOKEN``. It runs locally; only its moves
go over the websocket. (Agents written against this repo's ``BaseAgent`` can use
``pkmn_engine.PokeEnvAgentAdapter`` instead of subclassing ``Player``.)
"""

import argparse
import asyncio
import os

from poke_env import AccountConfiguration, ServerConfiguration
from poke_env.player import Player


class MyBot(Player):
    def choose_move(self, battle):
        if battle.available_moves:
            return self.create_order(max(battle.available_moves, key=lambda m: m.base_power))
        return self.choose_random_move(battle)


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--opponent", required=True, help="Username of the served agent.")
    parser.add_argument("--username", default="MyBot", help="Your bot's username.")
    parser.add_argument("--server", default="localhost:8000", help="Showdown host:port.")
    parser.add_argument("--format", default="gen9randombattle")
    parser.add_argument("--battles", type=int, default=1)
    parser.add_argument("--token", default=os.environ.get("ARENA_TOKEN"),
                        help="Token of a registered name. Default: $ARENA_TOKEN. Never put it in a URL or a repo.")
    args = parser.parse_args()

    server = ServerConfiguration(
        websocket_url=f"ws://{args.server}/showdown/websocket",
        authentication_url="https://play.pokemonshowdown.com/action.php?",
    )
    bot = MyBot(
        account_configuration=AccountConfiguration(args.username, None),
        server_configuration=server,
        battle_format=args.format,
        start_listening=not args.token,
    )
    if args.token:
        # A registered name logs in with its token. Listening starts after the login is in place.
        async def log_in(split_message):
            await bot.ps_client.send_message(f"/trn {bot.ps_client.username},0,arenatoken:{args.token}")

        bot.ps_client.log_in = log_in
        bot.ps_client._listening_coroutine = asyncio.run_coroutine_threadsafe(bot.ps_client.listen(), bot.ps_client.loop)
    await bot.send_challenges(args.opponent, n_challenges=args.battles)
    print(f"{args.username}: won {bot.n_won_battles} of {bot.n_finished_battles}")


if __name__ == "__main__":
    asyncio.run(main())
