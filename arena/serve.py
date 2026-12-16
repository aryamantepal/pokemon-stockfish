"""Keep an agent logged in on a Pokémon Showdown server, accepting challenges from anyone.

    python -m arena.serve --agent v0-heuristic --username Alakazam

Humans challenge it from a Showdown client connected to the server, and other bots
challenge it with poke-env (see examples/challenge_bot.py). Battles run one at a
time under the benchmark's deadline and forfeit policy.

``--results FILE`` appends one JSON line per finished battle, with the agent's clock
record for that battle (``arena.runner.new_battle_clock``) and the ``format`` it was
played in. The hosted front page and ``arena.leaderboard`` read ``opponent`` and
``outcome`` from these lines, so leave that shape alone: files already on disk must
keep loading.

``--trainers`` also accepts the trainer-lineup formats (``arena.trainers``) and plays the trainer's
team in each. The hosted bots do so without the flag (``arena.bots.VARIANTS``). Those battles are
a different game from the leaderboard's, so their results go to ``<results file stem>-trainer.jsonl``
beside the main file and the front page does not read them.

``--accounts FILE`` looks the challenger up in the Arena's accounts file (``arena.accounts``) when a
battle ends and adds ``league`` (``human``, ``cpu`` or ``llm``, as the challenger declared it when
registering) to the record. A name with no account gets no ``league`` and is unverified on the boards.

``--team`` takes a team file, or a directory of them (one team per ``*.txt``, chosen at random for each
battle; the record's ``team`` is the file's stem). A fixed-team format with no ``--team`` plays the
pool in ``arena/teams/<format>/`` (``arena.team_pool``): ``MewtwoOU`` serves ``gen9ou`` that way, and
its results are a board of their own.

``--replays DIR`` also saves a Showdown replay page per finished battle at
``DIR/<battle tag>.html`` and adds ``replay``, the page's URL path, to the record.

A username like ``Mewtwo2`` is another copy of Mewtwo (see ``arena.bots``). The
hosted Arena runs one process per copy, and the leaderboard joins every copy's file
into one entry. ``MewtwoLong`` serves the long-timer format without a ``--format``
flag, and its results are a separate board. Without ``--timeout``, a hosted name gets its own decision clock
(``arena.bots.DECISION_TIMEOUTS``: 10 s for Arceus, 0.5 s for the rest).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from arena.accounts import league_for
from arena.bots import canonical_agent_spec, decision_timeout, format_for_username, serves_trainer_formats
from arena.replay import render_replay_html
from arena.runner import is_fixed_team_format, load_agent_from_path, load_team, new_battle_clock, showdown_username
from arena.team_pool import default_pool, load_team_pool, pick_team
from arena.server import parse_server_address, server_configuration
from arena.trainers import is_trainer_format, trainer_formats, trainer_team
from pkmn_engine.agent import BaseAgent, PokeEnvAgentAdapter

logger = logging.getLogger(__name__)

SERVER_WAIT_SECONDS = 60.0

# How long to wait for a battle to start after accepting; a challenge that was
# cancelled (or is a duplicate) never starts one
ACCEPT_TIMEOUT_SECONDS = 10.0

SAFE_BATTLE_TAG = re.compile(r"[a-z0-9-]+")
# Protocol messages that carry text a player typed. A replay is served from our
# domain, so chat and raw HTML stay out of it.
PLAYER_TEXT_MESSAGES = frozenset({"c", "c:", "chat", "raw", "html", "uhtml", "uhtmlchange"})
REPLAY_URL = "/replays/{}.html"
REPLAY_TITLE = "Pokémon Stockfish Arena"


def result_record(
    battle: Any, username: str, clock: Optional[dict] = None, replay: Optional[str] = None,
    battle_format: Optional[str] = None, league: Optional[str] = None, team: Optional[str] = None,
) -> dict:
    """A finished battle from the served agent's point of view. ``clock`` is the agent's
    record of it (``TimedAgentWrapper.pop_battle_clock``); ``replay`` is the URL path of its
    replay page, ``battle_format`` the format it was played in and ``league`` the league the
    challenger registered in (``arena.accounts``). ``team`` is the name of the team the bot played, from its
    team pool. Each is left out of the record when there is none."""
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
    if battle_format:
        record["format"] = battle_format
    if league:
        record["league"] = league
    if team:
        record["team"] = team
    return record


def results_path_for(results: str, battle_format: str) -> str:
    """Where a battle's result line goes: trainer battles beside the main file, not in it."""
    if not is_trainer_format(battle_format):
        return results
    path = Path(results)
    return str(path.with_name(f"{path.stem}-trainer{path.suffix}"))


def write_replay(battle: Any, directory: str) -> str:
    """Saves the battle's replay page and returns its URL path. Chat and raw HTML
    that players sent are left out, since the page is served from our domain."""
    tag = battle.battle_tag
    if not SAFE_BATTLE_TAG.fullmatch(tag):
        raise ValueError(f"not a safe replay file name: {tag!r}")
    protocol = [
        "|".join(message)
        for message in battle._replay_data
        if len(message) < 2 or message[1] not in PLAYER_TEXT_MESSAGES
    ]
    page = render_replay_html(
        protocol, battle.opponent_username or "?", battle.player_username,
        battle_format=REPLAY_TITLE, replay_id=tag, home_url="/",
    )
    # "x": a reused battle number (a reset counter) must not replace an older battle's page
    with open(Path(directory, f"{tag}.html"), "x", encoding="utf-8") as f:
        f.write(page)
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
    player: Any, username: str, max_battles: Optional[int], results: Optional[str], replays: Optional[str] = None,
    battle_format: Optional[str] = None, accounts: Optional[str] = None, team_pool: Optional[Dict[str, str]] = None,
) -> None:
    """Accepts queued challenges one at a time. Runs on poke-env's event loop.

    With a ``team_pool``, each non-trainer battle plays a team picked from it at random.

    poke-env's own ``accept_challenges`` waits forever if a queued challenge was
    withdrawn (or queued twice), so we accept with a timeout and move on.
    """
    from poke_env.player.player import to_id_str

    await player.ps_client.logged_in.wait()
    played = 0
    recorded = set()
    own_team = player._team
    while max_battles is None or played < max_battles:
        challenger = to_id_str(await player._challenge_queue.get())
        challenged_format = player.challenge_formats.pop(challenger, player.base_format)
        team_name = None
        if is_trainer_format(challenged_format):
            player.use_format(challenged_format, trainer_team(challenged_format))
        elif team_pool:
            team_name, team_text = pick_team(team_pool)
            player.use_format(challenged_format, team_text)
        else:
            player.use_format(challenged_format, None)
            player._team = own_team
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
            played_format = battle.format or battle_format
            league = league_for(accounts, battle.opponent_username or "")
            record = result_record(
                battle, username, player.outer.timed.pop_battle_clock(battle.battle_tag), replay, played_format, league, team_name)
            logger.info(describe_result(record))
            if results:
                path = results_path_for(results, played_format or "")
                try:
                    with open(path, "a", encoding="utf-8") as f:
                        f.write(json.dumps(record) + "\n")
                except OSError as e:
                    logger.error("Couldn't record the result in %s: %s", path, e)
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
    trainers: bool = False,
    accounts: Optional[str] = None,
    team_pool: Optional[Dict[str, str]] = None,
) -> None:
    """Accepts challenges one battle at a time, forever (or until ``max_battles``).

    ``trainers`` also accepts the trainer-lineup formats and plays the trainer's team in each.
    ``team_pool`` (name -> team) plays a random one of those teams in every other battle."""
    from poke_env import AccountConfiguration

    adapter = PokeEnvAgentAdapter(
        agent,
        timeout_seconds=timeout_seconds,
        account_configuration=AccountConfiguration(username, None),
        # On the hosted Arena the bots and Showdown restart together, and Showdown takes a few
        # seconds to listen, so wait for it instead of failing into a systemd restart
        server_configuration=server_configuration(server_host, server_port, wait_seconds=SERVER_WAIT_SECONDS),
        battle_format=battle_format,
        team=team,
        extra_formats=trainer_formats() if trainers else (),
        # Showdown's battle timer makes an opponent who leaves or stops moving lose,
        # so an abandoned battle can't block the queue forever
        start_timer_on_battle_start=True,
        log_level=logging.WARNING,  # poke-env logs every protocol message at INFO
    )
    await run_player(adapter.player, username, battle_format, f"{server_host}:{server_port}", max_battles, results, replays, accounts, team_pool)


async def run_player(
    player: Any, username: str, battle_format: str, where: str, max_battles: Optional[int] = None,
    results: Optional[str] = None, replays: Optional[str] = None, accounts: Optional[str] = None,
    team_pool: Optional[Dict[str, str]] = None,
) -> None:
    """Accepts ``player``'s challenges until ``max_battles``, or until the connection to the server
    (``where``, for the error message) drops. Shared by ``serve`` and ``arena.remote``."""
    from poke_env.concurrency import handle_threaded_coroutines

    logger.info("%s is waiting for %s challenges on %s", username, battle_format, where)
    accepting = asyncio.ensure_future(
        handle_threaded_coroutines(_accept_loop(player, username, max_battles, results, replays, battle_format, accounts, team_pool), player.ps_client.loop)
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
            raise ConnectionError(f"Lost the connection to the Showdown server at {where}")
    await accepting


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Serve an agent on a Pokémon Showdown server.")
    parser.add_argument("--agent", default="v0-heuristic", help="Agent name or path. Default: v0-heuristic.")
    parser.add_argument("--username", default=None, help="Showdown username (letters/digits, max 18). Default: from the agent.")
    parser.add_argument("--format", default=None,
                        help="Format to accept. Default: gen9randombattle, or the format a hosted name serves "
                             "(MewtwoLong: gen9randombattlelongtimer).")
    parser.add_argument("--trainers", action="store_true",
                        help="Also accept the trainer-lineup formats (gen9trainer...). Hosted bot names do without the flag.")
    parser.add_argument("--team", default=None,
                        help="Team file (Showdown export) for fixed-team formats, or a directory of them (one is picked at random "
                             "for each battle). Default for gen9ou: the pool in arena/teams/gen9ou/.")
    parser.add_argument("--server", default="localhost:8000", help="Showdown host:port. Default: localhost:8000.")
    parser.add_argument("--timeout", type=float, default=None,
                        help="Seconds per decision: 0.5 for the CPU League (default); the LLM League allows up to 300. "
                             "A hosted name with its own clock (Arceus: 10) uses that one when this is not given.")
    parser.add_argument("--max-battles", type=int, default=None, help="Stop after this many battles. Default: never.")
    parser.add_argument("--results", default=None, help="Append each finished battle to this file as a JSON line.")
    parser.add_argument("--replays", default=None, help="Save a replay page of each finished battle in this directory.")
    parser.add_argument("--accounts", default=None,
                        help="The Arena's accounts file. Each result line gets the challenger's declared league, if it registered.")
    args = parser.parse_args(argv)

    if args.username is not None and not (args.username.isalnum() and len(args.username) <= 18):
        parser.error("--username must be 1-18 letters or digits")
    try:
        host, port = parse_server_address(args.server)
        pool = None
        team = None
        if args.team and Path(args.team).is_dir():
            pool = load_team_pool(args.team)
        else:
            team = load_team(args.team)
        if args.results:
            open(args.results, "a", encoding="utf-8").close()  # fail now, not after the first battle
        if args.replays:
            os.makedirs(args.replays, exist_ok=True)
    except (ValueError, OSError) as e:
        parser.error(str(e))

    agent = load_agent_from_path(canonical_agent_spec(args.agent))
    username = args.username or showdown_username(agent.name, "")
    battle_format = args.format or format_for_username(username)
    timeout = args.timeout if args.timeout is not None else decision_timeout(username)
    if is_fixed_team_format(battle_format) and not args.team:
        try:
            pool = default_pool(battle_format)
        except (ValueError, OSError) as e:
            parser.error(str(e))
        if pool is None:
            parser.error(f"{battle_format} needs --team")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    try:
        asyncio.run(serve(agent, username, battle_format, team, host, port, args.max_battles, timeout, args.results, args.replays,
                         args.trainers or serves_trainer_formats(username), args.accounts, pool))
    except ConnectionError as e:
        sys.exit(str(e))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
