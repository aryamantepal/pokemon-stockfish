"""Connecting to a local Pokémon Showdown server."""

from __future__ import annotations

import socket
from typing import Any


def is_showdown_running(host: str = "localhost", port: int = 8000, timeout: float = 0.5) -> bool:
    """Checks if a Pokémon Showdown server is listening on the target host and port."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def parse_server_address(address: str, default_port: int = 8000) -> tuple[str, int]:
    """Parses 'host', 'host:port' or ':port' into (host, port)."""
    host, sep, port = address.strip().rpartition(":")
    if not sep:
        host, port = address.strip(), str(default_port)
    if not port.isdigit():
        raise ValueError(f"Invalid Showdown server address {address!r}; expected host or host:port")
    return host or "localhost", int(port)


def server_configuration(host: str, port: int) -> Any:
    """poke-env ServerConfiguration for a running server; raises ConnectionError if it is offline."""
    from poke_env import ServerConfiguration

    if not is_showdown_running(host, port):
        raise ConnectionError(
            f"Pokémon Showdown server is not running on {host}:{port}.\n\n"
            "To start a local Pokémon Showdown server:\n"
            "  1. Install (once): scripts/setup_showdown.sh\n"
            "  2. Launch: cd .showdown && node pokemon-showdown start --no-security"
        )
    return ServerConfiguration(
        websocket_url=f"ws://{host}:{port}/showdown/websocket",
        # Showdown servers verify logins with the main login server, as in poke-env's own configs
        authentication_url="https://play.pokemonshowdown.com/action.php?",
    )
