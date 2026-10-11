import subprocess
import sys
import pytest
from unittest.mock import patch

from arena.runner import load_agent_from_path, run_showdown_tournament
from arena.server import ShowdownServerManager


def test_cli_fast_sim_execution():
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "arena.run",
            "--challenger",
            "v0-heuristic",
            "--benchmark",
            "random",
            "--matches",
            "2",
            "--engine",
            "fast-sim",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert "POKÉMON STOCKFISH BENCHMARK SCORECARD" in result.stdout
    assert "Engine: fast-sim" in result.stdout


def test_showdown_tournament_offline_error():
    challenger = load_agent_from_path("v0-heuristic")
    benchmark = load_agent_from_path("random")

    with patch.object(ShowdownServerManager, "is_running", return_value=False):
        with pytest.raises(ConnectionError) as exc_info:
            run_showdown_tournament(
                challenger=challenger,
                benchmark=benchmark,
                matches=1,
                server_port=8000,
            )
        assert "Pokémon Showdown server is not running" in str(exc_info.value)
