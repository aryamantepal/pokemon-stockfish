from unittest.mock import patch

import pytest

from arena.server import is_showdown_running, server_configuration


def test_is_showdown_running_success():
    with patch("socket.create_connection") as mock_conn:
        mock_conn.return_value.__enter__.return_value = None
        assert is_showdown_running("localhost", 8000) is True


def test_is_showdown_running_failure():
    with patch("socket.create_connection", side_effect=OSError("Connection refused")):
        assert is_showdown_running("localhost", 8000) is False


def test_server_configuration_points_at_the_server():
    with patch("arena.server.is_showdown_running", return_value=True):
        config = server_configuration("127.0.0.1", 9000)
    assert config.websocket_url == "ws://127.0.0.1:9000/showdown/websocket"


def test_server_configuration_explains_how_to_start_an_offline_server():
    with patch("arena.server.is_showdown_running", return_value=False):
        with pytest.raises(ConnectionError, match="node pokemon-showdown start --no-security"):
            server_configuration("localhost", 8000)


def _unused_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_server_configuration_waits_then_gives_up_on_a_server_that_never_starts():
    import time

    port = _unused_port()
    start = time.monotonic()
    with pytest.raises(ConnectionError, match="not running"):
        server_configuration("127.0.0.1", port, wait_seconds=0.3)
    assert 0.3 <= time.monotonic() - start < 2


def test_wait_for_showdown_returns_once_the_server_answers():
    from arena.server import wait_for_showdown

    with patch("arena.server.is_showdown_running", side_effect=[False, False, True]), patch("time.sleep") as sleep:
        assert wait_for_showdown("localhost", 8000, wait_seconds=60, interval=0.01) is True
    assert sleep.call_count == 2
