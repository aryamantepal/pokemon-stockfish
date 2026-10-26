"""Keep an agent logged in on a Pokémon Showdown server, accepting challenges from anyone.

    python -m arena.serve --agent v0-heuristic --username Alakazam

Humans challenge it from a Showdown client connected to the server; other bots
challenge it with poke-env (see examples/challenge_bot.py). Battles run one at a
time under the benchmark's deadline/forfeit policy. With ``--results FILE`` each
finished battle is appended to FILE as one JSON line, with the agent's clock
record for that battle (``arena.runner.new_battle_clock``). The hosted front page
and ``arena.leaderboard`` read these lines as they are (``opponent`` and
``outcome``); leave that shape alone so files already on disk keep loading.
With ``--replays DIR`` each finished battle also gets a Showdown replay page,
``DIR/<battle tag>.html``, and its record gains ``replay``, the page's URL path.
A username like ``Mewtwo2`` is another copy of Mewtwo (see ``arena.bots``);
the hosted Arena runs one process per copy, and the leaderboard joins every
copy's file into one entry.
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import json
import logging
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List, Optional

from arena.bots import canonical_agent_spec
from arena.runner import is_fixed_team_format, load_agent_from_path, load_team, new_battle_clock, showdown_username
from arena.server import parse_server_address, server_configuration
from pkmn_engine.agent import BaseAgent, PokeEnvAgentAdapter

logger = logging.getLogger(__name__)

# How long to wait for a battle to start after accepting; a challenge that was
# cancelled (or is a duplicate) never starts one
ACCEPT_TIMEOUT_SECONDS = 10.0

SAFE_BATTLE_TAG = re.compile(r"[a-z0-9-]+")
# Protocol messages that carry text a player typed. A replay is served from our
# domain, so chat and raw HTML stay out of it.
PLAYER_TEXT_MESSAGES = frozenset({"c", "c:", "chat", "raw", "html", "uhtml", "uhtmlchange"})
REPLAY_URL = "/replays/{}.html"


def result_record(battle: Any, username: str, clock: Optional[dict] = None, replay: Optional[str] = None) -> dict:
    """A finished battle from the served agent's point of view. ``clock`` is the agent's
    record of it (``TimedAgentWrapper.pop_battle_clock``); ``replay`` is the URL path of its
    replay page, left out of the record when there is none."""
    clock = clock or new_battle_clock()
    record = {
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "bot": username,
        "opponent": battle.opponent_username or "?",
        "outcome": "won" if battle.won else "lost" if battle.lost else "tied",
        "turns": battle.turn,
        "battle": battle.battle_tag,
        "timeouts": clock["timeouts"],
        "random_moves": clock["random_moves"],
        "max_decision_ms": round(clock["max_decision_ms"]),
        "forfeited": clock["forfeited"],
    }
    if replay:
        record["replay"] = replay
    return record


def write_replay(battle: Any, directory: str) -> str:
    """Saves the battle's replay page and returns its URL path.

    Works on a copy of the battle with the players' text removed, so the battle
    keeps its full log. ``<`` and ``>`` go too (Showdown names may contain them),
    because poke-env pastes names and the log into the page unescaped.
    """
    tag = battle.battle_tag
    if not SAFE_BATTLE_TAG.fullmatch(tag):
        raise ValueError(f"not a safe replay file name: {tag!r}")

    def plain(text: Optional[str]) -> Optional[str]:
        return text.replace("<", "").replace(">", "") if text else text

    shown = copy.copy(battle)
    shown._replay_data = [
        [plain(part) for part in message]
        for message in battle._replay_data
        if len(message) < 2 or message[1] not in PLAYER_TEXT_MESSAGES
    ]
    shown._player_username = plain(battle._player_username)
    shown._opponent_username = plain(battle._opponent_username)
    shown.save_replay(Path(directory) / f"{tag}.html")
    return REPLAY_URL.format(tag)


def describe_result(record: dict) -> str:
    """One log line for a result record."""
    line = f"{record['bot']} {record['outcome']} vs {record['opponent']} in {record['turns']} turns ({record['battle']})"
    timeouts, others = record.get("timeouts", 0), record.get("random_moves", 0) - record.get("timeouts", 0)
    if timeouts:
        line += f", {timeouts} missed deadline{'s' if timeouts != 1 else ''}"
    if others > 0:
        line += f", {others} other random move{'s' if others != 1 else ''}"
    if record.get("forfeited"):
        line += ", forfeited"
    return line


async def _accept_loop(
    player: Any, username: str, max_battles: Optional[int], results: Optional[str], replays: Optional[str] = None
) -> None:
    """Accepts queued challenges one at a time. Runs on poke-env's event loop.

    poke-env's own ``accept_challenges`` waits forever if a queued challenge was
    withdrawn (or queued twice), so we accept with a timeout and move on.
    """
    from poke_env.player.player import to_id_str

    await player.ps_client.logged_in.wait()
    played = 0
    recorded = set()
    while max_battles is None or played < max_battles:
        challenger = to_id_str(await player._challenge_queue.get())
        await player.ps_client.accept_challenge(challenger, player.next_team)
        try:
            await asyncio.wait_for(player._battle_semaphore.acquire(), ACCEPT_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            logger.info("Challenge from %s is gone (cancelled or already handled); skipping.", challenger)
            continue
        await player._battle_count_queue.join()
        played += 1
        for battle in player.battles.values():
            if not battle.finished or battle.battle_tag in recorded:
                continue  # e.g. a late-starting challenge we'd given up on
            recorded.add(battle.battle_tag)
            replay = None
            if replays:
                try:
                    replay = write_replay(battle, replays)
                except Exception as e:  # also poke-env internals changing; the result below still counts
                    logger.error("Couldn't save the replay of %s in %s: %s", battle.battle_tag, replays, e)
            record = result_record(battle, username, player.outer.timed.pop_battle_clock(battle.battle_tag), replay)
            logger.info(describe_result(record))
            if results:
                try:
                    with open(results, "a", encoding="utf-8") as f:
                        f.write(json.dumps(record) + "\n")
                except OSError as e:
                    logger.error("Couldn't record the result in %s: %s", results, e)
        if all(battle.finished for battle in player.battles.values()):
            player.reset_battles()  # a long-running server shouldn't keep every past battle
            # Also drops a clock that a decision still running at the end of its battle re-created
            player.outer.timed.battle_clocks.clear()
            recorded.clear()


async def serve(
    agent: BaseAgent,
    username: str,
    battle_format: str = "gen9randombattle",
    team: Optional[str] = None,
    server_host: str = "localhost",
    server_port: int = 8000,
    max_battles: Optional[int] = None,
    timeout_seconds: float = 0.500,
    results: Optional[str] = None,
    replays: Optional[str] = None,
) -> None:
    """Accepts challenges one battle at a time, forever (or until ``max_battles``)."""
    from poke_env import AccountConfiguration
    from poke_env.concurrency import handle_threaded_coroutines

    adapter = PokeEnvAgentAdapter(
        agent,
        timeout_seconds=timeout_seconds,
        account_configuration=AccountConfiguration(username, None),
        server_configuration=server_configuration(server_host, server_port),
        battle_format=battle_format,
        team=team,
        # Showdown's battle timer makes an opponent who leaves or stops moving lose,
        # so an abandoned battle can't block the queue forever
        start_timer_on_battle_start=True,
        log_level=logging.WARNING,  # poke-env logs every protocol message at INFO
    )
    logger.info("%s is waiting for %s challenges on %s:%d", username, battle_format, server_host, server_port)
    player = adapter.player
    accepting = asyncio.ensure_future(
        handle_threaded_coroutines(_accept_loop(player, username, max_battles, results, replays), player.ps_client.loop)
    )
    # poke-env stops listening quietly when the server goes away; stop too, so a
    # supervisor (systemd on the hosted Arena) can restart us. The listener is
    # private to poke-env, so do without the check if a release renames it.
    listener = getattr(player.ps_client, "_listening_coroutine", None)
    if listener is not None:
        listening = asyncio.wrap_future(listener)
        await asyncio.wait({accepting, listening}, return_when=asyncio.FIRST_COMPLETED)
        if listening.done():
            accepting.cancel()
            raise ConnectionError(f"Lost the connection to the Showdown server at {server_host}:{server_port}")
    await accepting


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Serve an agent on a Pokémon Showdown server.")
    parser.add_argument("--agent", default="v0-heuristic", help="Agent name or path. Default: v0-heuristic.")
    parser.add_argument("--username", default=None, help="Showdown username (letters/digits, max 18). Default: from the agent.")
    parser.add_argument("--format", default="gen9randombattle", help="Format to accept. Default: gen9randombattle.")
    parser.add_argument("--team", default=None, help="Team file (Showdown export) for fixed-team formats.")
    parser.add_argument("--server", default="localhost:8000", help="Showdown host:port. Default: localhost:8000.")
    parser.add_argument("--timeout", type=float, default=0.5,
                        help="Seconds per decision: 0.5 for the CPU League (default), 60 for the LLM League.")
    parser.add_argument("--max-battles", type=int, default=None, help="Stop after this many battles. Default: never.")
    parser.add_argument("--results", default=None, help="Append each finished battle to this file as a JSON line.")
    parser.add_argument("--replays", default=None, help="Save a replay page of each finished battle in this directory.")
    args = parser.parse_args(argv)

    if is_fixed_team_format(args.format) and not args.team:
        parser.error(f"{args.format} needs --team")
    if args.username is not None and not (args.username.isalnum() and len(args.username) <= 18):
        parser.error("--username must be 1-18 letters or digits")
    try:
        host, port = parse_server_address(args.server)
        team = load_team(args.team)
        if args.results:
            open(args.results, "a", encoding="utf-8").close()  # fail now, not after the first battle
        if args.replays:
            os.makedirs(args.replays, exist_ok=True)
    except (ValueError, OSError) as e:
        parser.error(str(e))

    agent = load_agent_from_path(canonical_agent_spec(args.agent))
    username = args.username or showdown_username(agent.name, "")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    try:
        asyncio.run(serve(agent, username, args.format, team, host, port, args.max_battles, args.timeout, args.results, args.replays))
    except ConnectionError as e:
        sys.exit(str(e))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
