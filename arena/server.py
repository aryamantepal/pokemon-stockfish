"""Local Pokémon Showdown server manager and health check utilities."""

from __future__ import annotations

import socket
from typing import Any, Optional


def is_showdown_running(host: str = "localhost", port: int = 8000, timeout: float = 0.5) -> bool:
    """Checks if a Pokémon Showdown server is listening on the target host and port."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (socket.error, OSError):
        return False


def parse_server_address(address: str, default_port: int = 8000) -> tuple[str, int]:
    """Parses 'host', 'host:port' or ':port' into (host, port)."""
    host, sep, port = address.strip().rpartition(":")
    if not sep:
        host, port = address.strip(), str(default_port)
    if not port.isdigit():
        raise ValueError(f"Invalid Showdown server address {address!r}; expected host or host:port")
    return host or "localhost", int(port)


class ShowdownServerManager:
    """Manages connections and configuration for a local Pokémon Showdown server."""

    def __init__(self, host: str = "localhost", port: int = 8000):
        self.host = host
        self.port = port

    def is_running(self, timeout: float = 0.5) -> bool:
        """Returns True if the Showdown server is reachable."""
        return is_showdown_running(self.host, self.port, timeout=timeout)

    def get_server_configuration(self) -> Any:
        """Returns poke-env ServerConfiguration for connecting to this server."""
        try:
            from poke_env import LocalhostServerConfiguration, ServerConfiguration

            if self.host in ("localhost", "127.0.0.1") and self.port == 8000:
                return LocalhostServerConfiguration

            # Custom host/port
            server_url = f"{self.host}:{self.port}"
            return ServerConfiguration(
                websocket_url=f"ws://{server_url}/showdown/websocket",
                authentication_url=f"http://{server_url}/action.php?",
            )

        except ImportError:
            return None

    @staticmethod
    def get_start_instructions() -> str:
        """Returns instructions for launching a local Pokémon Showdown server."""
        return (
            "To start a local Pokémon Showdown server:\n"
            "  1. Install (once): scripts/setup_showdown.sh\n"
            "  2. Launch: cd .showdown && node pokemon-showdown start --no-security"
        )

    def check_or_raise(self) -> None:
        """Raises ConnectionError with clear instructions if server is offline."""
        if not self.is_running():
            raise ConnectionError(
                f"Pokémon Showdown server is not running on {self.host}:{self.port}.\n\n"
                f"{self.get_start_instructions()}"
            )
