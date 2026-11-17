"""PokeChampMCTS tests. They use FakeLLM and the free engine, so they cost nothing."""

from agents.pokechamp_mcts import search
from agents.pokechamp_mcts.agent import PokeChampMCTS
from agents.pokechamp.fake_llm import FakeLLM
from arena.runner import load_agent_from_path
from pkmn_engine.deterministic import DeterministicEngine
from tests.test_pokechamp import lethal_position


def reply(messages):
    text = messages[-1]["content"]
    return "0.5" if "probability that" in text else "1. shadowball\n2. tackle\n3. psychic"


def run(llm=None, seed=0, **kwargs):
    llm = llm or FakeLLM(reply)
    kwargs.setdefault("max_iterations", 60)
    return search.mcts(llm, lethal_position(), DeterministicEngine(seed=42), seed=seed, **kwargs), llm


def test_finds_the_shadow_ball_ko():
    action, _ = run()
    assert action.choice == "shadowball"


def test_llm_calls_stay_within_budget():
    _, llm = run()
    assert 2 <= len(llm.calls) <= search.LLM_CALL_BUDGET
    roles = [c.meta["role"] for c in llm.calls]
    assert roles[:2] == ["propose", "predict"]
    assert set(roles[2:]) <= {"evaluate"}


def test_deterministic_for_a_fixed_seed():
    results = [run(seed=7)[0] for _ in range(2)]
    assert results[0] == results[1]


def test_respects_the_time_limit():
    ticks = iter(range(1000))
    llm = FakeLLM(reply)
    action = search.mcts(
        llm, lethal_position(), DeterministicEngine(seed=42),
        max_iterations=10_000, time_limit=3.0, clock=lambda: next(ticks),
    )
    assert action is not None
    assert next(ticks) < 50  # the loop stopped after about 3 ticks, not 10,000 iterations


def test_agent_decides_with_the_search():
    agent = PokeChampMCTS(llm=FakeLLM(reply))
    agent._engine = DeterministicEngine(seed=42)
    agent.reset("b1")
    assert agent.name == "PokeChampMCTS"
    assert agent.choose_action(lethal_position()).choice == "shadowball"
    assert not agent.fallback_used


def test_loads_from_path(monkeypatch):
    monkeypatch.setenv("MISTRAL_API_KEY", "not-a-real-key")  # construction reads it; no call is made
    agent = load_agent_from_path("agents/pokechamp_mcts/agent.py")
    assert type(agent).__name__ == "PokeChampMCTS"
    assert agent.name == "PokeChampMCTS"
