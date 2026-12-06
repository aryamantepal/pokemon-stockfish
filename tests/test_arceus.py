"""Arceus: the no-LLM PokeChamp search at a fixed setting that the environment cannot change."""

import agents.pokechamp_nollm.agent as nollm
from agents.arceus import agent as arceus
from agents.arceus.agent import Arceus
from agents.pokechamp_nollm.agent import PokeChampNoLLM

ENV = {
    "POKECHAMP_DEPTH": "3", "POKECHAMP_TOPK": "5", "POKECHAMP_TOPK_REPLIES": "4", "POKECHAMP_SAMPLES": "1",
    "POKECHAMP_SAMPLES2": "9", "POKECHAMP_LAMBDA": "0.5", "POKECHAMP_BUDGET_MS": "400", "POKECHAMP_DECISION_LOG": "/dev/null",
}


def test_settings_are_fixed_and_ignore_the_environment(monkeypatch):
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    bot = Arceus()
    assert bot.name == "Arceus"
    assert (bot.depth, bot.top_k, bot.top_k_replies) == (2, 2, 2)
    assert (bot.samples, bot.samples2) == (8, 2)
    assert bot.reduce is min  # lambda 1.0 is the worst reply
    assert bot.budget_ms == 0 and bot.decision_log == ""
    # The same environment does change the nollm agent, so the check above means something.
    other = PokeChampNoLLM()
    assert (other.depth, other.top_k, other.top_k_replies, other.samples, other.samples2) == (3, 5, 4, 1, 9)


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
            return ["a", "b"]

    monkeypatch.setattr(nollm, "minimax", fake_minimax)
    monkeypatch.setattr(nollm, "heuristic_roles", lambda engine, sweep_value=None, monotone_eval=True: type("Roles", (), {"budget": None})())
    bot = Arceus()
    bot._engine = object()
    bot.speed_beliefs = False  # State here is a stub with no move history
    assert bot.choose_action(State()) == "chosen"
    assert seen["depth"] == 2 and seen["budget"] is None
    assert (seen["top_k"], seen["top_k_replies"], seen["samples"], seen["samples2"]) == (2, 2, 8, 2)
    assert seen["reduce"] is min


def test_the_constants_are_the_measured_setting():
    assert (arceus.DEPTH, arceus.TOP_K, arceus.TOP_K_REPLIES, arceus.SAMPLES, arceus.SAMPLES2, arceus.LAMBDA) == (2, 2, 2, 8, 2, 1.0)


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


def test_arceus_cpu_is_arceus_with_a_400_ms_budget(monkeypatch):
    from agents.arceus_cpu.agent import BUDGET_MS, ArceusCPU

    for name in ("POKECHAMP_DEPTH", "POKECHAMP_TOPK", "POKECHAMP_SAMPLES", "POKECHAMP_BUDGET_MS"):
        monkeypatch.setenv(name, "7")
    a, b = ArceusCPU(), Arceus()
    assert BUDGET_MS == 400.0 and a.budget_ms == 400.0 and b.budget_ms == 0.0
    assert (a.depth, a.top_k, a.top_k_replies, a.samples, a.samples2) == (b.depth, b.top_k, b.top_k_replies, b.samples, b.samples2)
