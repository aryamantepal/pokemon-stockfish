"""Offline behavior checks: no API keys, requests, or paid calls."""
import json

import pytest

from agents.pokechamp.fake_llm import FakeLLM
from agents.pokellmon.agent import PokeLLMonAgent, observation
from arena.llm import LLMError
from pkmn_engine.action import Action
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState

KNOWLEDGE = {"moves": {"tackle": "An attack.", "shadowball": "May lower Special Defense."},
             "abilities": {"dryskin": "Water attacks heal this Pokémon."}}


def position():
    me = PokemonState("gengar", ("ghost", "poison"), 200, 200, moves=[
        MoveInfo("tackle", "Tackle", "normal", 40, 1, "physical"),
        MoveInfo("shadowball", "Shadow Ball", "ghost", 80, 1, "special")])
    opp = PokemonState("toxicroak", ("poison", "fighting"), 200, 200, ability="dryskin")
    return BattleState("b1", 1, me, [me], opp, [opp], BattleField())


def agent(replies):
    return PokeLLMonAgent(llm=FakeLLM(replies), knowledge=KNOWLEDGE)


def test_majority_vote_is_three_independent_identical_prompts():
    bot = agent(['{"action":0}', '{"action":1}', '{"action":1}'])
    assert bot.choose_action(position()) == Action.create_move("shadowball")
    assert len(bot.llm.calls) == 3
    assert all(c.messages == bot.llm.calls[0].messages for c in bot.llm.calls)
    assert bot.llm.events[-1]["votes"] == [0, 1, 1]


def test_tie_uses_first_valid_sample_and_rejects_illegal_choice():
    bot = agent(['{"action":1}', '{"action":0}', '{"action":999}'])
    assert bot.choose_action(position()) == Action.create_move("shadowball")
    assert len(bot.llm.events[-1]["sample_errors"]) == 1


@pytest.mark.parametrize("reply", ['{"action":true}', '{"action":-1}', 'bad JSON', '[]'])
def test_invalid_samples_fall_back_and_report_it(reply):
    bot = agent([reply] * 3)
    state = position()
    assert bot.choose_action(state) in state.get_legal_actions()
    assert bot.llm_battle_summary("b1")["llm_fallback"]


def test_provider_failure_and_exhausted_budget():
    bot = agent([LLMError("offline")] * 3)
    assert bot.choose_action(position()) in position().get_legal_actions()
    assert bot.fallback_used
    bot.llm.budget_exhausted = True
    bot.choose_action(position())
    assert len(bot.llm.calls) == 3


def test_history_copies_mutable_state_and_resets_between_battles():
    bot = agent(lambda messages: '{"action":0}')
    state = position()
    bot.choose_action(state)
    state.turn_number += 1
    state.opponent_active.current_hp = 150
    state.opponent_active.status = "brn"
    bot.choose_action(state)
    prompt = json.loads(bot.llm.calls[-1].messages[-1]["content"])
    changes = prompt["recent_history"][0]["observed_changes"]
    assert "opponent toxicroak current_hp: 200 -> 150" in changes
    assert "opponent toxicroak status: None -> brn" in changes
    assert prompt["recent_history"][0]["our_action"] == "move:tackle"
    state.battle_id = "b2"
    bot.choose_action(state)
    assert json.loads(bot.llm.calls[-1].messages[-1]["content"])["recent_history"] == []


def test_knowledge_includes_effects_and_tera_type_matchups():
    state = position()
    state.opponent_active.terastallized = True
    state.opponent_active.tera_type = "water"
    view = observation(state, KNOWLEDGE)
    assert "heal" in view["opponent_active"]["ability_effect"]
    assert view["opponent_active"]["incoming_type_multipliers"]["electric"] == 2
    assert "Defense" in view["own_active"]["moves"][1]["effect"]


def test_server_legal_actions_preserve_tera_and_forced_switch():
    state = position()
    state.available_actions = [Action.create_move("shadowball", True), Action.create_move("tackle")]
    state.available_actions_key = state._request_key()
    bot = agent(['{"action":0}'] * 3)
    assert bot.choose_action(state).terastallize
    state.force_switch = True
    state.available_actions = [Action.create_switch("pikachu")]
    state.available_actions_key = state._request_key()
    assert bot.choose_action(state) == Action.create_switch("pikachu")
    assert len(bot.llm.calls) == 3


def test_arena_path_loader_constructs_the_correct_agent(monkeypatch):
    from agents.pokellmon import agent as module
    from arena.runner import load_agent_from_path
    monkeypatch.setenv("POKELLMON_PROVIDER", "ollama")
    monkeypatch.setenv("POKELLMON_MODEL", "test")
    monkeypatch.setattr(module, "load_knowledge", lambda: KNOWLEDGE)
    # The path loader imports a separate module; patch its shared dependencies.
    monkeypatch.setattr("agents.pokellmon.knowledge.load_knowledge", lambda: KNOWLEDGE)
    monkeypatch.setattr(module.LLMClient, "from_env", lambda *a, **kw: FakeLLM(['{"action":1}'] * 3))
    bot = load_agent_from_path("agents/pokellmon/agent.py")
    assert bot.name == "PokeLLMon"
    assert bot.choose_action(position()) == Action.create_move("shadowball")


def test_deepseek_disables_thinking_for_short_action_responses():
    class RecordingLLM(FakeLLM):
        provider = "deepseek"

        def chat(self, messages, **kwargs):
            assert kwargs["thinking"] == {"type": "disabled"}
            return super().chat(messages, **kwargs)

    bot = PokeLLMonAgent(llm=RecordingLLM(['{"action":0}'] * 3), knowledge=KNOWLEDGE)
    assert bot.choose_action(position()) == Action.create_move("tackle")
