import socket
from unittest.mock import patch
import pytest

from arena.server import ShowdownServerManager, is_showdown_running


def test_is_showdown_running_success():
    with patch("socket.create_connection") as mock_conn:
        mock_conn.return_value.__enter__.return_value = None
        assert is_showdown_running("localhost", 8000) is True


def test_is_showdown_running_failure():
    with patch("socket.create_connection", side_effect=OSError("Connection refused")):
        assert is_showdown_running("localhost", 8000) is False


def test_showdown_server_manager_config():
    manager = ShowdownServerManager(host="localhost", port=8000)
    config = manager.get_server_configuration()
    assert config is not None

    custom_manager = ShowdownServerManager(host="127.0.0.1", port=9000)
    custom_config = custom_manager.get_server_configuration()
    assert custom_config is not None
    assert "9000" in custom_config.websocket_url



def test_showdown_server_manager_check_or_raise():
    manager = ShowdownServerManager(host="localhost", port=8000)
    with patch.object(manager, "is_running", return_value=False):
        with pytest.raises(ConnectionError) as exc_info:
            manager.check_or_raise()
        assert "node pokemon-showdown start --no-security" in str(exc_info.value)
