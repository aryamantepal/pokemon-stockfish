"""PokeChampHybrid: Mewtwo's evaluation blended with the LLM's leaf scores. No API calls."""

import pytest

from agents.pokechamp import search
from agents.pokechamp.fake_llm import FakeLLM
from agents.pokechamp_hybrid import search as hybrid
from agents.pokechamp_hybrid.agent import PokeChampHybrid
from agents.v1_search.agent import SearchBot
from arena.runner import load_agent_from_path
from pkmn_engine.action import Action
from pkmn_engine.deterministic import DeterministicEngine
from tests.test_pokechamp import lethal_position


def scripted(score: str = "0.5", order: str = "tackle\nshadowball"):
    def reply(messages):
        ask = messages[-1]["content"].lower()
        if "most likely to choose" in ask:
            return "psychic"
        if "probability" in ask:
            return score
        return order
    return FakeLLM(reply)


def test_the_formula_is_on_the_llms_scale():
    bot = SearchBot(engine=DeterministicEngine(seed=42))
    state = lethal_position()
    value = hybrid.formula_score(bot, state, search.opponent_view(state))
    assert 0.5 < value < 1  # Gengar is ahead: full HP against a 180 HP Alakazam
    assert hybrid.blend(1.0, 0.0) == pytest.approx(hybrid.FORMULA_WEIGHT)


def test_finds_the_ko_with_the_same_llm_calls_as_pokechamp():
    llm = scripted()
    engine = DeterministicEngine(seed=42)
    action = search.minimax(lethal_position(), 1, hybrid.hybrid_roles(llm, engine), engine)
    assert action == Action.create_move("shadowball")
    assert [c.meta["role"] for c in llm.calls] == ["propose", "predict", "evaluate"]


def test_the_formula_breaks_a_flat_llm_tie():
    """With every LLM score at 0.5, the leaves are still ranked: the formula sees the HP difference."""
    llm = scripted("0.5")
    engine = DeterministicEngine(seed=42)
    state = lethal_position()
    state.opponent_active.current_hp = 200  # nobody is KO'd this turn, so both actions reach a leaf
    roles = hybrid.hybrid_roles(llm, engine)
    values = dict(search._action_values(engine, state, search.opponent_view(state), 1, roles))
    assert values[Action.create_move("shadowball")] > values[Action.create_move("tackle")]


def test_agent_decides_and_loads_from_its_path(monkeypatch):
    agent = PokeChampHybrid(llm=scripted())
    agent._engine = DeterministicEngine(seed=42)  # not Showdown's simulator: the result mustn't depend on what's installed
    agent.reset("b1")
    assert agent.choose_action(lethal_position()) == Action.create_move("shadowball")
    monkeypatch.setenv("MISTRAL_API_KEY", "not-a-real-key")  # building the client needs one; no call is made
    assert type(load_agent_from_path("agents/pokechamp_hybrid/agent.py")).__name__ == "PokeChampHybrid"
