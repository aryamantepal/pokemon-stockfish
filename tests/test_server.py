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
