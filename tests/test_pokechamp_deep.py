"""PokeChampDeep: depth-2 search, pruned, cached, parallel. No API key, no cost."""

import threading

import pytest

from agents.pokechamp import search
from agents.pokechamp.agent import PokeChampAgent
from agents.pokechamp.fake_llm import FakeLLM
from agents.pokechamp_deep import search as deep
from agents.pokechamp_deep.agent import PokeChampDeep
from arena.runner import load_agent_from_path
from pkmn_engine.action import Action
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine.state import BattleField, BattleState
from tests.test_pokechamp import lethal_position, mon, move

# root: propose + predict + 2 leaves. Ply 2: 2 nodes x (propose + predict) + 3 leaves (the fourth ends the battle).
EXPECTED_CALLS = 2 + 2 + 4 + 3


def flat_llm(order="shadowball\ntackle"):
    """Proposes `order`, predicts psychic, scores every position 0.5: depth 1 can't tell moves apart."""
    def reply(messages):
        ask = messages[-1]["content"].lower()
        if "most likely to choose" in ask:
            return "psychic"
        if "probability" in ask:
            return "0.5"
        return order
    return FakeLLM(reply)


def two_turn_position():
    """Shadow Ball doesn't KO a 1200 HP Alakazam this turn but two of them do; two Tackles don't."""
    gengar = mon("Gengar", ("ghost",), spe=300, spa=350, moves=[move("tackle", "normal", 40), move("shadowball", "ghost")])
    alakazam = mon("Alakazam", ("psychic",), hp=1200, spe=250, moves=[move("psychic", "psychic", 10)])
    alakazam.max_hp = 1200
    return BattleState("b1", 1, gengar, [gengar], alakazam, [alakazam], BattleField())


def test_finds_the_shadow_ball_ko():
    llm = flat_llm("tackle\nshadowball")
    action = deep.minimax_deep(lethal_position(), search.llm_roles(llm), DeterministicEngine(seed=42))
    assert action == Action.create_move("shadowball")


def test_depth_2_sees_a_win_next_turn_that_depth_1_misses():
    state = two_turn_position()
    roles = search.llm_roles(flat_llm("tackle\nshadowball"))
    one = search.minimax(state, 1, roles, DeterministicEngine(seed=42))
    two = deep.minimax_deep(state, roles, DeterministicEngine(seed=42))
    assert one == Action.create_move("tackle")  # flat scores tie, so the first proposal wins
    assert two == Action.create_move("shadowball")


def test_call_count_is_exact_and_within_budget():
    llm = flat_llm("tackle\nshadowball")
    cached = deep.CachingLLM(llm)
    deep.minimax_deep(two_turn_position(), search.llm_roles(cached), DeterministicEngine(seed=42))
    assert len(llm.calls) == EXPECTED_CALLS
    assert len(llm.calls) == cached.calls <= deep.MAX_CALLS


def test_worst_case_calls_fit_the_budget():
    assert deep.worst_case_calls() == 42 <= deep.MAX_CALLS


def test_cache_dedupes_repeated_prompts_across_threads():
    llm = FakeLLM(lambda messages: "0.5")
    cached = deep.CachingLLM(llm)
    prompt = [{"role": "user", "content": "same"}]
    threads = [threading.Thread(target=lambda: cached.chat(prompt, meta={})) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    cached.chat([{"role": "user", "content": "other"}])
    assert len(llm.calls) == cached.calls == 2


def test_cache_does_not_keep_failures():
    llm = FakeLLM([RuntimeError("boom"), "ok"])
    cached = deep.CachingLLM(llm)
    prompt = [{"role": "user", "content": "x"}]
    with pytest.raises(RuntimeError):
        cached.chat(prompt)
    assert cached.chat(prompt).text == "ok"


def test_agent_decides_with_a_fake_llm_and_falls_back_when_broke():
    agent = PokeChampDeep(llm=flat_llm())
    agent._engine = DeterministicEngine(seed=42)  # not Showdown's simulator: the result mustn't depend on what's installed
    agent.reset("b1")
    state = lethal_position()
    assert agent.name == "PokeChampDeep"
    assert agent.choose_action(state) == Action.create_move("shadowball")
    assert not agent.fallback_used
    llm = FakeLLM()
    llm.budget_exhausted = True
    broke = PokeChampDeep(llm=llm)
    broke.reset("b1")
    assert broke.choose_action(state) in state.get_legal_actions() and broke.fallback_used


def test_plain_pokechamp_still_searches_depth_1():
    llm = flat_llm("tackle\nshadowball")
    agent = PokeChampAgent(llm=llm)
    agent._engine = DeterministicEngine(seed=42)  # on Showdown's simulator Tackle also KOs, leaving nothing to evaluate
    agent.choose_action(lethal_position())
    assert [c.meta["role"] for c in llm.calls] == ["propose", "predict", "evaluate"]


def test_loads_from_its_path(monkeypatch):
    monkeypatch.setenv("MISTRAL_API_KEY", "not-a-real-key")  # building the client needs one; no call is made
    agent = load_agent_from_path("agents/pokechamp_deep/agent.py")
    assert type(agent).__name__ == "PokeChampDeep"


def test_a_second_ply_node_with_no_replies_keeps_its_first_ply_score():
    assert deep._deeper_value([[], []], 0.3) == 0.3  # no replies: an empty min would be inf, a sure win
    assert deep._deeper_value([], 0.3) == 0.3  # no actions
    assert deep._deeper_value([[0.2, 0.5], [0.4, 0.1]], 0.3) == 0.2  # max over ours of min over theirs


def test_no_replies_at_the_root_does_not_crash_or_call_everything_a_win():
    engine = DeterministicEngine(seed=42)
    heuristic = search.heuristic_roles(engine)
    roles = search.Roles(propose=heuristic.propose, predict=lambda opp_state: [], evaluate=heuristic.evaluate)
    assert deep.minimax_deep(lethal_position(), roles, engine) == lethal_position().get_legal_actions()[0]
