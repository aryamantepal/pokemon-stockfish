"""Arceus: the no-LLM PokeChamp search at a fixed setting that the environment cannot change."""

import pytest

import agents.pokechamp_nollm.agent as nollm
from agents.arceus import agent as arceus
from agents.arceus.agent import Arceus
from agents.pokechamp_nollm.agent import PokeChampNoLLM
from pkmn_engine.action import Action

ENV = {
    "POKECHAMP_DEPTH": "3", "POKECHAMP_TOPK": "5", "POKECHAMP_TOPK_REPLIES": "4", "POKECHAMP_SAMPLES": "1",
    "POKECHAMP_SAMPLES2": "9", "POKECHAMP_LAMBDA": "0.5", "POKECHAMP_BUDGET_MS": "400", "POKECHAMP_DECISION_LOG": "/dev/null",
}


def test_settings_are_fixed_and_ignore_the_environment(monkeypatch):
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    bot = Arceus()
    assert bot.name == "Arceus"
    assert (bot.depth, bot.top_k, bot.top_k_replies) == (2, 4, 3)
    assert (bot.samples, bot.samples2) == (8, 2)
    assert bot.reduce is min  # lambda 1.0 is the worst reply
    assert bot.budget_ms == 0 and bot.decision_log == ""
    # The same environment does change the nollm agent, so the check above means something.
    other = PokeChampNoLLM()
    assert (other.depth, other.top_k, other.top_k_replies, other.samples, other.samples2) == (3, 5, 4, 1, 9)


def test_the_server_can_set_a_time_limit(monkeypatch):
    from pathlib import Path

    from agents.arceus_cpu.agent import ArceusCPU

    monkeypatch.delenv("ARCEUS_BUDGET_MS", raising=False)
    assert Arceus().budget_ms == 0
    monkeypatch.setenv("ARCEUS_BUDGET_MS", "6000")
    assert Arceus().budget_ms == 6000 and ArceusCPU().budget_ms == 400
    unit = (Path(__file__).resolve().parent.parent / "deploy" / "arena-bot@.service").read_text()
    assert "\nEnvironment=ARCEUS_BUDGET_MS=6000\n" in unit


def test_a_search_past_the_limit_is_answered_and_logged(monkeypatch, caplog):
    """The simulator never answers: Arceus still plays a legal move at its limit and says it was cut short."""
    import threading

    from arena.sim import create_sample_team
    from pkmn_engine.state import BattleField, BattleState

    release = threading.Event()

    class Stuck:
        def step(self, *a, **k):
            release.wait(30)
            raise RuntimeError("released")
        step_many = step

    monkeypatch.setenv("ARCEUS_BUDGET_MS", "50")
    team1, team2 = create_sample_team("p1"), create_sample_team("p2")
    state = BattleState("b", 1, team1[0], list(team1), team2[0], [team2[0]], BattleField())
    agent = Arceus()
    agent._engine = Stuck()
    try:
        assert agent.choose_action(state) in state.get_legal_actions()
        assert not release.is_set() and agent._search_thread.is_alive()
        assert "search cut short at 50 ms, played its heuristic answer" in caplog.text
    finally:
        release.set()
        agent._search_thread.join(5)


def test_the_search_gets_those_settings(monkeypatch):
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    seen = {}

    def fake_minimax(state, depth, roles, engine, **kwargs):
        seen.update(depth=depth, budget=roles.budget, **kwargs)
        return "chosen"

    class State:
        opponent_active = object()

        def get_legal_actions(self):
            return [Action.create_move("a"), Action.create_move("b")]

    monkeypatch.setattr(nollm, "minimax", fake_minimax)
    monkeypatch.setattr(nollm, "heuristic_roles", lambda engine, sweep_value=None, monotone_eval=True: type("Roles", (), {"budget": None})())
    bot = Arceus()
    bot._engine = object()
    bot.speed_beliefs = False  # State here is a stub with no move history
    assert bot.choose_action(State()) == "chosen"
    assert seen["depth"] == 2 and seen["budget"] is None
    assert (seen["top_k"], seen["top_k_replies"], seen["samples"], seen["samples2"]) == (4, 3, 8, 2)
    assert seen["reduce"] is min


def test_the_constants_are_the_measured_setting():
    assert (arceus.DEPTH, arceus.TOP_K, arceus.TOP_K_REPLIES, arceus.SAMPLES, arceus.SAMPLES2, arceus.LAMBDA) == (2, 4, 3, 8, 2, 1.0)


def test_a_lookahead_engine_that_fails_falls_back_to_the_fast_sim():
    """Showdown's simulator rejects the fast sim's made-up species (p1-Cinderace); the agent must still move."""
    from arena.sim import create_sample_team
    from pkmn_engine.state import BattleField, BattleState

    class Broken:
        def step(self, *a, **k):
            raise RuntimeError("Unidentified species: p1cinderace")
        step_many = step

    team1, team2 = create_sample_team("p1"), create_sample_team("p2")
    me, opp = team1[0], team2[0]
    state = BattleState("b", 1, me, list(team1), opp, [opp], BattleField())
    agent = Arceus()
    agent._engine = Broken()
    assert agent.choose_action(state) in state.get_legal_actions()


def test_arceus_cpu_is_a_narrower_arceus_with_a_400_ms_budget(monkeypatch):
    from agents.arceus_cpu.agent import BUDGET_MS, ArceusCPU

    for name in ("POKECHAMP_DEPTH", "POKECHAMP_TOPK", "POKECHAMP_SAMPLES", "POKECHAMP_BUDGET_MS"):
        monkeypatch.setenv(name, "7")
    a, b = ArceusCPU(), Arceus()
    assert BUDGET_MS == 400.0 and a.budget_ms == 400.0 and b.budget_ms == 0.0
    assert (a.depth, a.samples, a.samples2) == (b.depth, b.samples, b.samples2)
    assert (a.top_k, a.top_k_replies) == (2, 2)  # the setting measured inside the budget


@pytest.mark.skipif(not __import__("pkmn_engine.showdown_sim", fromlist=["available"]).available(),
                    reason="needs node and a built Showdown (scripts/setup_showdown.sh)")
def test_sending_each_turns_rounds_at_once_changes_no_value(monkeypatch):
    """Arceus reads each turn's rounds from one ``ShowdownSimEngine.step_rounds`` request. On the same engine without
    it (one ``step_many`` call per round) the search finds the same values and the same action."""
    import importlib.util
    from pathlib import Path

    from agents.pokechamp import search
    from pkmn_engine.showdown_sim import ShowdownSimEngine

    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("perf_golden", root / "scripts" / "perf_golden.py")
    perf_golden = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(perf_golden)

    class OneCallPerRound:
        fills_hidden_info = True

        def __init__(self, engine):
            self.engine = engine

        def step(self, *a):
            return self.engine.step(*a)

        def step_many(self, *a, **k):
            return self.engine.step_many(*a, **k)

        def sample_sets(self, mons):
            return self.engine.sample_sets(mons)

    seen = []
    real = search._pruned_values

    def spy(*a, **k):
        seen.append(real(*a, **k))
        return seen[-1]

    monkeypatch.setattr(search, "_pruned_values", spy)
    positions = [s for s in perf_golden.load_positions() if not s.force_switch][2:5]  # real positions, 8 to 13 actions
    runs = []
    with ShowdownSimEngine(seed=42, workers=2) as at_once, ShowdownSimEngine(seed=42, workers=2) as one_by_one:
        for engine in (at_once, OneCallPerRound(one_by_one)):
            agent = Arceus()
            agent._engine = engine
            seen.clear()
            runs.append(([agent.choose_action(state) for state in positions], list(seen)))
    assert runs[0] == runs[1] and len(runs[0][1]) == len(positions)
