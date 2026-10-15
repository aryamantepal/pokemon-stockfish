"""Challenge a served agent with your own bot, from your own machine.

    pip install poke-env
    python examples/challenge_bot.py --opponent HeuristicBot --battles 3

Replace ``MyBot.choose_move`` with your agent. It runs locally; only its moves
go over the websocket. (Agents written against this repo's ``BaseAgent`` can use
``pkmn_engine.PokeEnvAgentAdapter`` instead of subclassing ``Player``.)
"""

import argparse
import asyncio

from poke_env import AccountConfiguration, ServerConfiguration
from poke_env.player import Player


class MyBot(Player):
    def choose_move(self, battle):
        # Example policy: the strongest available move, otherwise a random legal order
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
    args = parser.parse_args()

    server = ServerConfiguration(
        websocket_url=f"ws://{args.server}/showdown/websocket",
        authentication_url="https://play.pokemonshowdown.com/action.php?",
    )
    bot = MyBot(
        account_configuration=AccountConfiguration(args.username, None),
        server_configuration=server,
        battle_format=args.format,
    )
    await bot.send_challenges(args.opponent, n_challenges=args.battles)
    print(f"{args.username}: won {bot.n_won_battles} of {bot.n_finished_battles}")


if __name__ == "__main__":
    asyncio.run(main())
