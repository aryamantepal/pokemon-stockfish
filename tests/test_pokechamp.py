"""PokeChamp, built in steps. Every test here runs without an API key and costs nothing.

Tests marked ``todo`` fail until you write the function they exercise, and pass once you do
(pytest shows them as XFAIL, then XPASS). Run just these with ``pytest tests/test_pokechamp.py -v``.
Suggested order: prompts -> search with heuristic roles -> LLM roles -> the whole agent.
"""

import re

import pytest

from agents.pokechamp import prompts, search
from agents.pokechamp.agent import PokeChampAgent
from agents.pokechamp.fake_llm import FakeLLM
from arena.llm import LLMError
from pkmn_engine.action import Action
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState

todo = pytest.mark.xfail(raises=NotImplementedError, reason="not written yet", strict=False)

STATS = {"hp": 200, "atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 100}


def mon(species, types, hp=200, spe=100, spa=100, moves=()):
    return PokemonState(species=species, types=types, current_hp=hp, max_hp=200,
                        stats={**STATS, "spe": spe, "spa": spa}, moves=list(moves))


def move(id, type, power=80):
    return MoveInfo(id=id, name=id, type=type, base_power=power, accuracy=1.0, category="special")


def lethal_position():
    """Gengar outspeeds and KOs a 180 HP Alakazam with Shadow Ball; Tackle (about 110 damage) doesn't."""
    gengar = mon("Gengar", ("ghost",), spe=300, spa=350, moves=[move("shadowball", "ghost"), move("tackle", "normal", 40)])
    alakazam = mon("Alakazam", ("psychic",), hp=180, spe=250, moves=[move("psychic", "psychic", 90)])
    return BattleState("b1", 1, gengar, [gengar], alakazam, [alakazam], BattleField())


# --- Free tools you get for nothing ------------------------------------------


def test_fake_llm_replays_its_script_and_records_calls():
    llm = FakeLLM(["first", "second"])
    assert llm.chat([{"role": "user", "content": "hi"}], meta={"role": "propose"}).text == "first"
    assert llm.chat([]).text == "second"
    assert [c.meta for c in llm.calls] == [{"role": "propose"}, {}]
    with pytest.raises(LLMError):
        llm.chat([])


def test_agent_plays_heuristic_bot_once_the_budget_is_gone():
    llm = FakeLLM()
    llm.budget_exhausted = True
    agent = PokeChampAgent(llm=llm)
    agent.reset("b1")
    state = lethal_position()
    assert agent.choose_action(state) in state.get_legal_actions()
    assert agent.fallback_used


# --- Step 1: prompts.py ------------------------------------------------------


@todo
def test_parse_actions_keeps_legal_actions_in_order():
    state = lethal_position()
    actions = prompts.parse_actions("1. Tackle\n2. Shadow Ball\n3. Hyper Beam", state)
    assert [a.choice for a in actions] == ["tackle", "shadowball"]  # Hyper Beam isn't legal


@todo
def test_parse_score_reads_a_number_out_of_prose():
    assert prompts.parse_score("Score: 0.75 because Gengar is ahead") == pytest.approx(0.75)


@todo
def test_describe_mentions_both_actives_and_hp():
    text = prompts.describe(lethal_position())
    assert "Gengar" in text and "Alakazam" in text and "180" in text


# --- Step 2: search with heuristic roles (no LLM) ----------------------------


@todo
def test_depth_1_heuristic_search_finds_the_ko():
    engine = DeterministicEngine(seed=42)
    action = search.minimax(lethal_position(), 1, search.heuristic_roles(engine), engine)
    assert action == Action.create_move("shadowball")


@todo
def test_depth_0_search_is_just_the_evaluation():
    engine = DeterministicEngine(seed=42)
    roles = search.heuristic_roles(engine)
    state = lethal_position()
    opp = search.opponent_view(state)
    assert search.search(engine, state, opp, 0, roles) == roles.evaluate(state, opp)


# --- Step 3: the LLM roles, counted with FakeLLM ------------------------------


@todo
def test_count_llm_calls_for_one_decision():
    """Fixed scripts: propose 2 moves, predict 1 reply, score every leaf 0.5. How many calls is that?"""
    def reply(messages):
        ask = messages[-1]["content"].lower()  # every prompt describes the battle, so match the ask itself
        if "most likely to choose" in ask:
            return "psychic"
        if "probability" in ask:
            return "0.5"
        return "shadowball\ntackle"

    llm = FakeLLM(reply)
    engine = DeterministicEngine(seed=42)
    search.minimax(lethal_position(), 1, search.llm_roles(llm), engine)
    # One propose and one predict at the root (the opponent's options don't depend on ours), and one
    # evaluate for the Tackle leaf: the Shadow Ball leaf ends the battle, so it never reaches evaluate.
    assert [c.meta["role"] for c in llm.calls] == ["propose", "predict", "evaluate"]


def test_search_prefers_the_ko_now_over_one_next_turn():
    """Tackle listed first and a KO either way by turn 2: the sooner win has to score higher."""
    def reply(messages):
        ask = messages[-1]["content"].lower()
        if "most likely to choose" in ask:
            return "psychic"
        if "probability" in ask:
            return "0.5"
        return "tackle\nshadowball"

    action = search.minimax(lethal_position(), 2, search.llm_roles(FakeLLM(reply)), DeterministicEngine(seed=42))
    assert action == Action.create_move("shadowball")


def test_leaf_scores_come_back_in_order_when_sent_in_parallel():
    def reply(messages):  # the score is the opponent's HP in tenths, so each position's answer differs
        hp = int(re.search(r"Opponent active: \S+ \(\w+\) (\d+)/", messages[-1]["content"]).group(1))
        return str(hp / 1000)

    states = []
    for hp in (10, 50, 90, 130, 170):
        state = lethal_position()
        state.opponent_active.current_hp = hp
        states.append(state)
    llm = FakeLLM(reply)
    assert search.evaluate_leaves(llm, states) == [0.01, 0.05, 0.09, 0.13, 0.17]
    assert len(llm.calls) == 5
