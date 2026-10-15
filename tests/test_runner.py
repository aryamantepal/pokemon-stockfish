from agents.random.agent import RandomBot
from agents.v0_heuristic.agent import HeuristicBot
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


def test_load_agent_by_keyword():
    random_bot = load_agent_from_path("random")
    assert isinstance(random_bot, RandomBot)

    heuristic_bot = load_agent_from_path("v0-heuristic")
    assert isinstance(heuristic_bot, HeuristicBot)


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


def test_slow_agent_timeout_detection():
    import time
    from pkmn_engine.action import Action
    from pkmn_engine.agent import BaseAgent
    from pkmn_engine.state import BattleState

    class SlowAgent(BaseAgent):
        def choose_action(self, state: BattleState) -> Action:
            time.sleep(0.02)  # Simulate slow turn
            return state.get_legal_actions()[0]

    slow = SlowAgent("SlowBot")
    benchmark = RandomBot("Random")

    # Wrap with tiny timeout threshold to test timeout trigger
    from arena.runner import TimedAgentWrapper
    timed = TimedAgentWrapper(slow, timeout_seconds=0.005)
    state = BattleState(
        battle_id="b-slow",
        turn_number=1,
        active_pokemon=None,
        team=[],
        opponent_active=None,
        opponent_revealed_team=[],
        field=None,
        force_switch=False,
    )
    act = timed.choose_action(state)
    assert timed.timeout_count == 1
    assert act.choice == "struggle"

