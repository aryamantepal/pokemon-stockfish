"""Run a hosted agent on your own machine and let people challenge it on the live Arena.

    python -m arena.remote --agent agents/pokechamp/agent.py --username PokeChamp

The agent connects out to the Arena's websocket (``wss://arena.aryamantepal.com/showdown/websocket``),
so no inbound port is needed. Its name is reserved on the server. It logs in by proving it holds the
shared secret, ``ARENA_SECRET_<NAME>`` in ``.env.local`` (``deploy/README.md``, "Hosting a remote
agent"), then accepts challenges in the formats of its roster entry (``arena.remote_agents``), one
battle at a time. While it runs it pings the server every 20 seconds, which is what shows it online
on the front page. Stop it, or put the machine to sleep, and the page shows it offline within a
minute or two.

The server records the results, not this process, so they can't be faked from here. When the agent
sets ``fallback_used`` (``arena.llm.LLMAgent``) this process tells the server, which marks the battle
and leaves it off the board.

Login. Showdown's own login needs its login server, which the Arena doesn't use. Under the Arena's
``--no-security`` mode, ``/trn <name>,0,<token>`` accepts an empty token for any free name, and
``deploy/arena-guard.js`` accepts ``arena:<proof>`` for a reserved remote name, where the proof is
HMAC-SHA256(secret, "arena-login:<challstr>:<userid>"). The challstr is unique to this connection,
so the proof can't be replayed on another one, and the secret itself never crosses the wire.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import hmac
import logging
import os
import sys
import time
from typing import Any, Callable, List, Optional

from arena.bots import to_id
from arena.envfile import load_env_file
from arena.remote_agents import find_remote_agent, secret_variable
from arena.runner import load_agent_from_path
from arena.serve import run_player
from pkmn_engine.agent import BaseAgent, PokeEnvAgentAdapter

logger = logging.getLogger(__name__)

DEFAULT_URL = "wss://arena.aryamantepal.com/showdown/websocket"
AUTHENTICATION_URL = "https://play.pokemonshowdown.com/action.php?"  # poke-env needs one; no password means it is never called
DEFAULT_TIMEOUT_SECONDS = 240.0  # per decision; the long timer allows 300 s a turn
PING_SECONDS = 20.0
LOGIN_TIMEOUT_SECONDS = 30.0
MAX_BACKOFF_SECONDS = 60.0


class LoginRejected(Exception):
    """The server did not log us in: wrong secret, wrong name, or the name is not a hosted agent."""


def login_proof(secret: str, challenge: str, userid: str) -> str:
    """What goes after ``/trn <name>,0,``. Same as ``loginProof`` in ``deploy/arena-guard.js``."""
    digest = hmac.new(secret.encode(), f"arena-login:{challenge}:{userid}".encode(), hashlib.sha256).hexdigest()
    return "arena:" + digest


def attach_secret_login(ps_client: Any, secret: str) -> None:
    """Makes poke-env log in with a proof of ``secret`` instead of its own (login-server) flow."""

    async def log_in(split_message: List[str]) -> None:
        challenge = split_message[3]  # |challstr|<key id>|<challenge>
        proof = login_proof(secret, challenge, to_id(ps_client.username))
        await ps_client.send_message(f"/trn {ps_client.username},0,{proof}")

    handle_message = ps_client._handle_message

    async def handle(message: str) -> None:
        # poke-env raises on a refused name; keep the server's reason for _wait_for_login instead
        if "|nametaken|" in message:
            ps_client.login_error = message.split("|nametaken|", 1)[1].split("\n", 1)[0].split("|", 1)[-1]  # name|reason
            return
        await handle_message(message)

    ps_client.log_in = log_in
    ps_client._handle_message = handle
    ps_client.login_error = None


def server_configuration_for(url: str) -> Any:
    from poke_env import ServerConfiguration

    if not url.startswith(("ws://", "wss://")):
        raise ValueError(f"the Arena URL must start with ws:// or wss://, got {url!r}")
    return ServerConfiguration(websocket_url=url, authentication_url=AUTHENTICATION_URL)


async def _ping_loop(player: Any, interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await player.ps_client.send_message("/arenaping")
        except Exception as e:  # the connection is going; run_player notices and raises
            logger.debug("ping failed: %s", e)


def report_fallback(adapter: PokeEnvAgentAdapter) -> None:
    """Tells the server, once per battle, when the agent has played a decision on its fallback."""
    player, agent = adapter.player, adapter.agent
    decide = adapter.handle_choose_move
    flagged: set[str] = set()

    async def handle_choose_move(battle: Any) -> Any:
        order = await decide(battle)
        if getattr(agent, "fallback_used", False) and battle.battle_tag not in flagged:
            flagged.add(battle.battle_tag)
            await player.ps_client.send_message("/arenafallback", battle.battle_tag)
        return order

    adapter.handle_choose_move = handle_choose_move


async def _wait_for_login(player: Any, timeout: float) -> None:
    listener = getattr(player.ps_client, "_listening_coroutine", None)
    deadline = time.monotonic() + timeout
    while not player.ps_client.logged_in.is_set():
        if getattr(player.ps_client, "login_error", None):
            raise LoginRejected(
                f"the Arena refused {player.username}: {player.ps_client.login_error.rstrip('.')}. "
                "Check the secret in .env.local, and that the name is a hosted remote agent."
            )
        if listener is not None and listener.done():
            raise ConnectionError("could not connect to the Arena")
        if time.monotonic() > deadline:
            raise LoginRejected(
                f"the Arena did not log {player.username} in within {timeout:.0f}s. "
                "Check the secret in .env.local, and that the name is a hosted remote agent."
            )
        await asyncio.sleep(0.2)


async def serve_remote(
    agent: BaseAgent,
    username: str,
    secret: str,
    url: str = DEFAULT_URL,
    formats: Optional[tuple[str, ...]] = None,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    max_battles: Optional[int] = None,
    ping_seconds: float = PING_SECONDS,
    login_timeout: float = LOGIN_TIMEOUT_SECONDS,
) -> None:
    """Logs in to the Arena at ``url`` as ``username`` and accepts challenges one battle at a time.

    ``formats`` are the formats to accept, the first being the default; None takes them from the
    roster entry of ``username`` (``arena.remote_agents``). Raises ``LoginRejected`` when the server
    won't take the secret and ``ConnectionError`` when the connection drops."""
    from poke_env import AccountConfiguration

    entry = find_remote_agent(username)
    formats = formats or (entry.formats if entry else ("gen9randombattlelongtimer",))
    adapter = PokeEnvAgentAdapter(
        agent,
        timeout_seconds=timeout_seconds,
        account_configuration=AccountConfiguration(username, None),
        server_configuration=server_configuration_for(url),
        battle_format=formats[0],
        extra_formats=formats[1:],
        start_timer_on_battle_start=True,
        log_level=logging.WARNING,
        start_listening=False,  # attach the secret login before the server's first message can arrive
    )
    player = adapter.player
    attach_secret_login(player.ps_client, secret)
    player.ps_client._listening_coroutine = asyncio.run_coroutine_threadsafe(player.ps_client.listen(), player.ps_client.loop)
    report_fallback(adapter)
    await _wait_for_login(player, login_timeout)
    ping = asyncio.run_coroutine_threadsafe(_ping_loop(player, ping_seconds), player.ps_client.loop)
    try:
        await run_player(player, username, formats[0], url, max_battles)
    finally:
        ping.cancel()


def _secret_from_env(username: str) -> str:
    variable = secret_variable(username)
    secret = os.environ.get(variable, "").strip()
    if not secret:
        raise SystemExit(f"{variable} is not set. Put it in .env.local (deploy/README.md, Hosting a remote agent).")
    return secret


def main(argv: Optional[List[str]] = None, serve: Callable[..., Any] = serve_remote) -> None:
    parser = argparse.ArgumentParser(description="Run a hosted agent on this machine and serve it on the live Arena.")
    parser.add_argument("--agent", required=True, help="Agent file (one BaseAgent subclass, no-argument construction) or keyword.")
    parser.add_argument("--username", required=True, help="The agent's reserved name on the Arena, e.g. PokeChamp.")
    parser.add_argument("--url", default=None, help=f"Arena websocket. Default: $ARENA_URL, else {DEFAULT_URL}.")
    parser.add_argument("--formats", default=None,
                        help="Comma-separated formats to accept, the first the default. Default: the roster entry's.")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS, help="Seconds per decision. Default: 240.")
    parser.add_argument("--max-battles", type=int, default=None, help="Stop after this many battles. Default: never.")
    parser.add_argument("--env-file", default=".env.local", help="File with ARENA_SECRET_<NAME> and the API keys. Default: .env.local.")
    args = parser.parse_args(argv)

    if not (args.username.isalnum() and len(args.username) <= 18):
        parser.error("--username must be 1-18 letters or digits")
    load_env_file(args.env_file)
    secret = _secret_from_env(args.username)
    url = args.url or os.environ.get("ARENA_URL") or DEFAULT_URL
    formats = tuple(f.strip() for f in args.formats.split(",") if f.strip()) if args.formats else None
    agent = load_agent_from_path(args.agent)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

    backoff = 2.0
    while True:
        try:
            asyncio.run(serve(agent, args.username, secret, url, formats, args.timeout, args.max_battles))
            return
        except LoginRejected as e:
            sys.exit(str(e))  # retrying would only repeat the failed login
        except ConnectionError as e:
            logger.warning("%s; trying again in %.0fs", e, backoff)
            time.sleep(backoff)
            backoff = min(backoff * 2, MAX_BACKOFF_SECONDS)
        except KeyboardInterrupt:
            return


if __name__ == "__main__":
    main()
