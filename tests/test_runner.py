import pytest

from agents.max_power.agent import MaxPowerBot
from agents.random.agent import RandomBot
from agents.v0_heuristic.agent import HeuristicBot
from agents.v1_search.agent import SearchBot
from arena.runner import load_agent_from_path, run_tournament
from arena.sim import BattleSimulator


def test_battle_simulator_runs_to_completion():
    sim = BattleSimulator(max_turns=50)
    bot1 = HeuristicBot("Bot1")
    bot2 = RandomBot("Bot2")

    result = sim.run_battle(bot1, bot2, battle_id="test-sim")
    assert result.turns > 0
    assert result.winner in ("Bot1", "Bot2", "draw")
    assert len(result.protocol) > 0


@pytest.mark.parametrize(
    "keyword, cls",
    [("random", RandomBot), ("max-power", MaxPowerBot), ("v0-heuristic", HeuristicBot), ("v1-search", SearchBot)],
)
def test_load_agent_by_keyword(keyword, cls):
    assert isinstance(load_agent_from_path(keyword), cls)


def test_load_agent_by_file_path():
    from pkmn_engine.agent import BaseAgent
    agent = load_agent_from_path("agents/v0_heuristic/agent.py")
    assert isinstance(agent, BaseAgent)
    assert agent.__class__.__name__ == "HeuristicBot"


def test_run_tournament_and_statistics():
    bot1 = HeuristicBot("HeuristicBot")
    bot2 = RandomBot("RandomBot")

    stats = run_tournament(bot1, bot2, matches=4)
    assert stats.total_matches == 4
    assert stats.challenger_wins + stats.benchmark_wins + stats.draws == 4
    assert stats.avg_turns > 0
    assert stats.challenger_timeouts == 0
    assert stats.avg_challenger_latency_ms < 500.0  # within 500ms budget


def test_faulty_agent_exception_handling():
    from pkmn_engine.action import Action
    from pkmn_engine.agent import BaseAgent
    from pkmn_engine.state import BattleState

    class CrashingAgent(BaseAgent):
        def choose_action(self, state: BattleState) -> Action:
            raise RuntimeError("Unexpected bot crash!")

    crashing = CrashingAgent("Crasher")
    benchmark = RandomBot("Random")

    # Tournament must complete safely without uncaught exceptions
    stats = run_tournament(crashing, benchmark, matches=2)
    assert stats.total_matches == 2
    assert stats.challenger_wins + stats.benchmark_wins + stats.draws == 2


def test_load_agent_prefers_class_defined_in_file(tmp_path):
    path = tmp_path / "agent.py"
    # The imported bot comes first both alphabetically and in the module
    path.write_text(
        "from agents.v0_heuristic.agent import HeuristicBot\n"
        "class MyAgent(HeuristicBot):\n"
        "    pass\n"
    )
    assert type(load_agent_from_path(str(path))).__name__ == "MyAgent"
