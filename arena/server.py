"""Connecting to a local Pokémon Showdown server."""

from __future__ import annotations

import logging
import socket
import time
from typing import Any

logger = logging.getLogger(__name__)


def is_showdown_running(host: str = "localhost", port: int = 8000, timeout: float = 0.5) -> bool:
    """Checks if a Pokémon Showdown server is listening on the target host and port."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def wait_for_showdown(host: str, port: int, wait_seconds: float, interval: float = 1.0) -> bool:
    """Checks for the server every ``interval`` seconds until it answers or ``wait_seconds`` pass."""
    deadline = time.monotonic() + wait_seconds
    if is_showdown_running(host, port):
        return True
    if wait_seconds <= 0:
        return False
    logger.info("Waiting up to %.0f s for the Showdown server on %s:%d", wait_seconds, host, port)
    while time.monotonic() < deadline:
        time.sleep(max(0.0, min(interval, deadline - time.monotonic())))
        if is_showdown_running(host, port):
            return True
    return False


def parse_server_address(address: str, default_port: int = 8000) -> tuple[str, int]:
    """Parses 'host', 'host:port' or ':port' into (host, port)."""
    host, sep, port = address.strip().rpartition(":")
    if not sep:
        host, port = address.strip(), str(default_port)
    if not port.isdigit():
        raise ValueError(f"Invalid Showdown server address {address!r}; expected host or host:port")
    return host or "localhost", int(port)


def server_configuration(host: str, port: int, wait_seconds: float = 0.0) -> Any:
    """poke-env ServerConfiguration for a running server. Waits up to ``wait_seconds`` for it to
    start, then raises ConnectionError if it is still offline."""
    from poke_env import ServerConfiguration

    if not wait_for_showdown(host, port, wait_seconds):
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
