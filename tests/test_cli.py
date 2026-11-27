import subprocess
import sys
import pytest
from unittest.mock import patch

from arena.runner import ArenaStatistics, load_agent_from_path, run_showdown_tournament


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

    with patch("arena.server.is_showdown_running", return_value=False):
        with pytest.raises(ConnectionError) as exc_info:
            run_showdown_tournament(
                challenger=challenger,
                benchmark=benchmark,
                matches=1,
                server_port=8000,
            )
        assert "Pokémon Showdown server is not running" in str(exc_info.value)


def _run_cli(*args):
    return subprocess.run([sys.executable, "-m", "arena.run", *args], capture_output=True, text=True)


def test_cli_rejects_fixed_team_format_on_fast_sim():
    result = _run_cli("--challenger", "random", "--format", "gen9ou")
    assert result.returncode == 2
    assert "gen9ou needs your own teams" in result.stderr


def test_cli_timeout_reaches_harness():
    from arena import run
    with patch.object(sys, "argv", ["arena.run", "--challenger", "random", "--timeout", "2.5"]), \
            patch("arena.run.run_tournament") as tournament, patch("arena.run.print_scorecard"):
        run.main()
    assert tournament.call_args.kwargs["timeout_seconds"] == 2.5


def test_round_robin_timeout_reaches_harness():
    from arena import round_robin
    stats = ArenaStatistics("random", "max-power", 1, 1, 0, 0, 1.0, 0.0, 0)
    with patch("arena.round_robin.run_showdown_tournament", return_value=stats) as tournament, \
            patch("arena.round_robin.format_results", return_value=""):
        round_robin.main(["--agents", "random", "max-power", "--matches", "1", "--timeout", "60"])
    assert tournament.call_args.kwargs["timeout_seconds"] == 60.0


def test_a_slow_llm_agent_gets_a_longer_battle_limit():
    from arena.run import battle_timeout
    assert battle_timeout(None, 0.5) == 600  # CPU League bots keep the 10-minute cap
    assert battle_timeout(None, 120) == 4800  # 40 decisions at a 2-minute clock
    assert battle_timeout(900, 120) == 900  # --battle-timeout wins


def test_cli_workers_only_with_the_local_engine():
    result = _run_cli("--challenger", "random", "--workers", "2")
    assert result.returncode == 2 and "--workers is only supported with --engine local" in result.stderr
    result = _run_cli("--challenger", "random", "--engine", "local", "--workers", "0")
    assert result.returncode == 2 and "--workers must be at least 1" in result.stderr


def test_cli_local_engine_reaches_the_runner():
    from arena import run
    with patch.object(sys, "argv", ["arena.run", "--challenger", "random", "--engine", "local", "--workers", "3",
                                    "--seed", "7", "--timeout", "2"]), \
            patch("arena.local.run_local_tournament") as tournament, patch("arena.run.print_scorecard"):
        run.main()
    kwargs = tournament.call_args.kwargs
    assert (kwargs["workers"], kwargs["seed"], kwargs["timeout_seconds"], kwargs["challenger"]) == (3, 7, 2.0, "random")


def test_cli_local_engine_rejects_fixed_team_formats_without_teams():
    result = _run_cli("--challenger", "random", "--engine", "local", "--format", "gen9ou")
    assert result.returncode == 2 and "needs a team for both sides" in result.stderr
