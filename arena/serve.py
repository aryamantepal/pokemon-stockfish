"""Keep an agent logged in on a Pokémon Showdown server, accepting challenges from anyone.

    python -m arena.serve --agent v0-heuristic --username HeuristicBot

Humans challenge it from a Showdown client connected to the server; other bots
challenge it with poke-env (see examples/challenge_bot.py). Battles run one at a
time under the benchmark's deadline/forfeit policy.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from typing import Any, List, Optional

from arena.runner import is_fixed_team_format, load_agent_from_path, load_team
from arena.server import ShowdownServerManager, parse_server_address
from pkmn_engine.agent import BaseAgent, PokeEnvAgentAdapter

logger = logging.getLogger(__name__)


def describe_result(battle: Any, username: str) -> str:
    """One log line for a finished battle, from the served agent's point of view."""
    opponent = battle.opponent_username or "?"
    outcome = "won" if battle.won else "lost" if battle.lost else "tied"
    return f"{username} {outcome} vs {opponent} in {battle.turn} turns ({battle.battle_tag})"


async def serve(
    agent: BaseAgent,
    username: str,
    battle_format: str = "gen9randombattle",
    team: Optional[str] = None,
    server_host: str = "localhost",
    server_port: int = 8000,
    max_battles: Optional[int] = None,
) -> None:
    """Accepts challenges one battle at a time, forever (or until ``max_battles``)."""
    from poke_env import AccountConfiguration

    server = ShowdownServerManager(host=server_host, port=server_port)
    server.check_or_raise()
    adapter = PokeEnvAgentAdapter(
        agent,
        account_configuration=AccountConfiguration(username, None),
        server_configuration=server.get_server_configuration(),
        battle_format=battle_format,
        team=team,
        log_level=logging.WARNING,  # poke-env logs every protocol message at INFO
    )
    player = adapter.player
    logger.info("%s is waiting for %s challenges on %s:%d", username, battle_format, server_host, server_port)

    played = 0
    while max_battles is None or played < max_battles:
        await player.accept_challenges(None, n_challenges=1)
        played += 1
        finished = [b for b in player.battles.values() if b.finished]
        if finished:
            logger.info(describe_result(finished[-1], username))


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Serve an agent on a Pokémon Showdown server.")
    parser.add_argument("--agent", default="v0-heuristic", help="Agent name or path. Default: v0-heuristic.")
    parser.add_argument("--username", default=None, help="Showdown username (letters/digits). Default: from the agent.")
    parser.add_argument("--format", default="gen9randombattle", help="Format to accept. Default: gen9randombattle.")
    parser.add_argument("--team", default=None, help="Team file (Showdown export) for fixed-team formats.")
    parser.add_argument("--server", default="localhost:8000", help="Showdown host:port. Default: localhost:8000.")
    parser.add_argument("--max-battles", type=int, default=None, help="Stop after this many battles. Default: never.")
    args = parser.parse_args(argv)

    if is_fixed_team_format(args.format) and not args.team:
        parser.error(f"{args.format} needs --team")
    try:
        host, port = parse_server_address(args.server)
    except ValueError as e:
        parser.error(str(e))

    agent = load_agent_from_path(args.agent)
    username = args.username or "".join(c for c in agent.name if c.isalnum())[:18]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    print(f"Challenge '{username}' ({args.format}) from a Showdown client at http://{host}:{port}")
    try:
        asyncio.run(serve(agent, username, args.format, load_team(args.team), host, port, args.max_battles))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
