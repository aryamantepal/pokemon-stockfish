import pytest

from agents.arceus.agent import Arceus
from agents.arceus_cpu.agent import ArceusCPU
from agents.max_power.agent import MaxPowerBot
from agents.random.agent import RandomBot
from agents.v0_heuristic.agent import HeuristicBot
from agents.v1_search.agent import SearchBot
from arena.runner import FailedMoveStats, SwitchingStats, challenger_failed_moves, challenger_switching, challenger_tera_turn, format_tera_summary, load_agent_from_path, run_tournament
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
    [
        ("random", RandomBot),
        ("magikarp", RandomBot),
        ("randombot", RandomBot),
        ("max-power", MaxPowerBot),
        ("rampardos", MaxPowerBot),
        ("v0-heuristic", HeuristicBot),
        ("alakazam", HeuristicBot),
        ("v1-search", SearchBot),
        ("mewtwo", SearchBot),
        ("searchbot", SearchBot),
        ("v2-pokechamp", Arceus),
        ("arceus", Arceus),
        ("v2-pokechamp-cpu", ArceusCPU),
        ("arceus-cpu", ArceusCPU),
    ],
)
def test_load_agent_by_keyword(keyword, cls):
    assert isinstance(load_agent_from_path(keyword), cls)


def test_load_agent_by_file_path():
    from pkmn_engine.agent import BaseAgent
    agent = load_agent_from_path("agents/v0_heuristic/agent.py")
    assert isinstance(agent, BaseAgent)
    assert agent.__class__.__name__ == "HeuristicBot"


def test_challenger_tera_turn_reads_our_side_only():
    class Battle:
        def __init__(self, role, messages):
            self.player_role = role
            self._replay_data = messages

    messages = [
        ["", "turn", "1"],
        ["", "-terastallize", "p2a: Garchomp", "Ground"],
        ["", "turn", "6"],
        ["", "move", "p1a: Pikachu", "Thunderbolt", "p2a: Garchomp"],
        ["", "-terastallize", "p1a: Pikachu", "Electric"],
    ]
    assert challenger_tera_turn(Battle("p1", messages)) == 6
    assert challenger_tera_turn(Battle("p2", messages)) == 1
    assert challenger_tera_turn(Battle("p1", [["", "turn", "3"]])) is None
    summary = format_tera_summary([1, None, 6, 2])
    assert "3/4 battles" in summary and "median turn 2" in summary and "turns 1-2: 2 (50.0%)" in summary


def test_challenger_switching_counts_voluntary_switches_and_kos_before_moving():
    class Battle:
        player_role = "p1"

        def __init__(self, messages):
            self._replay_data = messages

    def line(*parts):
        return ["", *parts]

    messages = [
        line("switch", "p1a: Pikachu", "Pikachu, L80", "100/100"),
        line("turn", "1"),
        line("move", "p2a: Garchomp", "Earthquake", "p1a: Pikachu"),  # Pikachu is KO'd before it moves
        line("-damage", "p1a: Pikachu", "0 fnt"),
        line("faint", "p1a: Pikachu"),
        line("switch", "p1a: Gyarados", "Gyarados, L80", "100/100"),  # forced
        line("turn", "2"),
        line("switch", "p1a: Pikachu", "Pikachu, L80", "100/100"),  # voluntary
        line("move", "p2a: Garchomp", "Earthquake", "p1a: Pikachu"),
        line("turn", "3"),
        line("move", "p1a: Pikachu", "Thunderbolt", "p2a: Garchomp"),  # moves first, then is KO'd: not counted
        line("move", "p2a: Garchomp", "Earthquake", "p1a: Pikachu"),
        line("-damage", "p1a: Pikachu", "0 fnt"),
        line("faint", "p1a: Pikachu"),
        line("turn", "4"),
        line("move", "p2a: Garchomp", "Toxic", "p1a: Gyarados"),
        line("-damage", "p1a: Gyarados", "0 fnt", "[from] psn"),  # residual damage: not counted
        line("faint", "p1a: Gyarados"),
    ]
    assert challenger_switching(Battle(messages)) == SwitchingStats(turns=4, voluntary_switches=1, ko_before_moving=1)
    assert challenger_switching(Battle([])) == SwitchingStats()


def test_challenger_failed_moves_counts_repeats_that_could_not_work():
    class Battle:
        player_role = "p2"

        def __init__(self, messages):
            self._replay_data = messages

    def line(*parts):
        return ["", *parts]

    messages = [
        line("turn", "5"),
        line("move", "p2a: Pikachu", "Fake Out", "", "[still]"),
        line("-hint", "Fake Out only works on your first turn out."),
        line("-fail", "p2a: Pikachu"),
        line("move", "p1a: Meowscarada", "Flower Trick", "p2a: Pikachu"),  # theirs: not counted
        line("turn", "6"),
        line("move", "p2a: Pikachu", "Protect", "p2a: Pikachu"),  # worked
        line("move", "p1a: Meowscarada", "Protect", "", "[still]"),
        line("-fail", "p1a: Meowscarada"),  # theirs
        line("turn", "7"),
        line("move", "p2a: Pikachu", "Protect", "", "[still]"),
        line("-fail", "p2a: Pikachu"),
        line("turn", "8"),
        line("move", "p2a: Snorlax", "Curse", "p2a: Snorlax"),  # nothing left to raise
        line("move", "p1a: Misdreavus", "Recover", "p1a: Misdreavus"),
        line("turn", "9"),
        line("move", "p2a: Snorlax", "Curse", "p2a: Snorlax"),
        line("-unboost", "p2a: Snorlax", "spe", "1"),
        line("turn", "10"),
        line("move", "p2a: Gengar", "Curse", "p1a: Misdreavus"),  # a Ghost's Curse hits the foe
        line("turn", "11"),
    ]
    stats = challenger_failed_moves(Battle(messages))
    assert stats == FailedMoveStats(moves=6, first_turn_moves=1, protects=1, curses=1)
    assert stats.failed == 3
    assert challenger_failed_moves(Battle([])) == FailedMoveStats()


def test_run_tournament_and_statistics():
    bot1 = HeuristicBot("HeuristicBot")
    bot2 = RandomBot("RandomBot")

    stats = run_tournament(bot1, bot2, matches=4)
    assert stats.total_matches == 4
    assert stats.challenger_wins + stats.benchmark_wins + stats.draws == 4
    assert stats.avg_turns > 0
    assert stats.challenger_timeouts == 0
    assert stats.avg_challenger_latency_ms < 500.0


def test_faulty_agent_exception_handling():
    from pkmn_engine.action import Action
    from pkmn_engine.agent import BaseAgent
    from pkmn_engine.state import BattleState

    class CrashingAgent(BaseAgent):
        def choose_action(self, state: BattleState) -> Action:
            raise RuntimeError("Unexpected bot crash!")

    crashing = CrashingAgent("Crasher")
    benchmark = RandomBot("Random")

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
