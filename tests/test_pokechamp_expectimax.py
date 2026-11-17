"""PokeChampExpectimax. Everything runs on FakeLLM and the fast sim: no API key, no cost."""

from types import SimpleNamespace

import pytest

from agents.pokechamp import search as pc_search
from agents.pokechamp.agent import PokeChampAgent
from agents.pokechamp.fake_llm import FakeLLM
from agents.pokechamp_expectimax import search as ex_search
from agents.pokechamp_expectimax.agent import PokeChampExpectimax
from arena.runner import load_agent_from_path
from pkmn_engine.action import Action
from pkmn_engine.deterministic import DeterministicEngine
from tests.test_pokechamp import lethal_position


def _script(messages):
    ask = messages[-1]["content"].lower()
    if "most likely to choose" in ask:
        return "psychic"
    if "probability" in ask:
        return "0.5"
    return "shadowball\ntackle"


def test_reply_weights_fall_with_rank_and_sum_to_one():
    w = ex_search.reply_weights(3)
    assert sum(w) == pytest.approx(1.0)
    assert w[0] > w[1] > w[2]
    assert w[0] / w[1] == pytest.approx(2.0)
    assert ex_search.blend([0.3]) == pytest.approx(0.3)


def test_still_finds_the_shadow_ball_ko():
    engine = DeterministicEngine(seed=42)
    action = ex_search.expectimax(lethal_position(), 1, pc_search.heuristic_roles(engine), engine)
    assert action == Action.create_move("shadowball")


def test_weighting_changes_the_choice():
    """A scores 1.0 against the likely reply and 0.1 against the unlikely one; B is a steady 0.5."""
    table = {("A", "likely"): 1.0, ("A", "unlikely"): 0.1, ("B", "likely"): 0.5, ("B", "unlikely"): 0.5}
    engine = SimpleNamespace(step=lambda s1, s2, ours, theirs: SimpleNamespace(
        winner=None, state1=(ours, theirs), state2=None))
    roles = pc_search.Roles(
        propose=lambda state: ["A", "B"],
        predict=lambda opp: ["likely", "unlikely"],
        evaluate=lambda position, _opp: table[position],
    )
    values = pc_search._action_values(engine, object(), object(), 1, roles)
    assert max(values, key=lambda p: p[1])[0] == "B"  # minimax: A's worst case is 0.1
    values = pc_search._action_values(engine, object(), object(), 1, roles, ex_search.blend)
    assert max(values, key=lambda p: p[1])[0] == "A"  # 0.25 * 0.1 + 0.75 * 0.7667 = 0.6 beats 0.5


def test_same_llm_call_count_as_pokechamp():
    roles_called = []
    for cls in (PokeChampAgent, PokeChampExpectimax):
        llm = FakeLLM(_script)
        agent = cls(llm=llm)
        agent._engine = DeterministicEngine(seed=42)
        agent.reset("b1")
        assert agent.choose_action(lethal_position()) == Action.create_move("shadowball")
        roles_called.append([c.meta["role"] for c in llm.calls])
    assert roles_called[0] == roles_called[1] == ["propose", "predict", "evaluate"]


def test_loads_through_the_arena_loader(monkeypatch):
    monkeypatch.setenv("MISTRAL_API_KEY", "dummy")  # construction needs a key; nothing is sent
    agent = load_agent_from_path("agents/pokechamp_expectimax/agent.py")
    assert type(agent).__name__ == "PokeChampExpectimax"
    assert agent.name == "PokeChampExpectimax"
