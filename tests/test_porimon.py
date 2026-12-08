"""Porimon: reply parsing, the legal-action guarantee, tools, short-term and long-term memory.

No test calls a model: every one runs over ``FakeLLM``.
"""

import dataclasses
import json

import pytest

from agents.pokechamp.fake_llm import FakeLLM
from agents.porimon.agent import PorimonAgent, parse_reply, reply_action_number
from agents.porimon.memory import BattleMemory, NoteStore
from agents.porimon.tools import precomputed_report, run_damage_calc
from pkmn_engine.damage_calc import calculate_damage
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState

STATS = {"hp": 200, "atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 100}


def mon(species, types, hp=200, spe=100, spa=100, moves=()):
    return PokemonState(species=species, types=types, current_hp=hp, max_hp=200,
                        stats={**STATS, "spe": spe, "spa": spa}, moves=list(moves))


def move(id, type, power=80):
    return MoveInfo(id=id, name=id, type=type, base_power=power, accuracy=1.0, category="special")


def position(battle_id="b1", turn=1, our_hp=200, opp_hp=180, last_turn_moves=()):
    gengar = mon("Gengar", ("ghost",), hp=our_hp, spe=300, spa=350, moves=[move("shadowball", "ghost"), move("tackle", "normal", 40)])
    clefable = mon("Clefable", ("fairy",), spe=80, moves=[move("moonblast", "fairy", 95)])
    alakazam = mon("Alakazam", ("psychic",), hp=opp_hp, spe=250, moves=[move("psychic", "psychic", 90)])
    return BattleState(battle_id, turn, gengar, [gengar, clefable], alakazam, [alakazam], BattleField(),
                       last_turn_moves=last_turn_moves)


def agent_with(replies, tools="precomputed", memory_dir="off", reflect=False):
    llm = FakeLLM(replies)
    agent = PorimonAgent(llm=llm, tools=tools, memory_dir=memory_dir, reflect=reflect)
    agent.reset("b1")
    return agent, llm


def test_parse_reply_reads_json_and_loose_text():
    assert parse_reply('{"thought": "x", "action": 2}') == {"thought": "x", "action": 2}
    assert parse_reply('Sure: ```json\n{"action": 3}\n```') == {"action": 3}
    assert parse_reply('thinking... "action": 4 oops') == {"action": 4}
    assert parse_reply("no idea") is None


@pytest.mark.parametrize("text, expected", [('{"action": 1}', 1), ('{"action": 4}', 4), ('{"action": 5}', None), ('{"action": 0}', None),
                                            ('{"action": "2"}', None), ('{"action": 1.5}', None), ('{"action": true}', None)])
def test_action_number_must_be_a_listed_integer(text, expected):
    assert reply_action_number(text, 4) == expected


def test_the_chosen_number_picks_that_legal_action():
    agent, llm = agent_with(['{"thought": "ko", "action": 1}'])
    state = position()
    assert agent.choose_action(state) == state.get_legal_actions()[0]
    assert len(llm.calls) == 1 and not agent.fallback_used
    prompt = llm.calls[0].messages[1]["content"]
    assert "1. Move shadowball" in prompt and "3. Switch to clefable" in prompt
    assert "Damage calculator" in prompt  # precomputed mode puts the report in the prompt


def test_one_bad_answer_gets_a_reminder_then_a_good_one_plays():
    agent, llm = agent_with(["I would attack.", '{"action": 2}'])
    state = position()
    assert agent.choose_action(state) == state.get_legal_actions()[1]
    assert len(llm.calls) == 2 and "not valid" in llm.calls[1].messages[-1]["content"]


@pytest.mark.parametrize("bad", ['{"action": 99}', "{}", "", '{"action": -1}'])
def test_two_bad_answers_play_the_fallback_which_is_legal(bad):
    agent, _ = agent_with([bad, bad])
    state = position()
    assert agent.choose_action(state) in state.get_legal_actions()
    assert agent.fallback_used


def test_a_model_error_plays_the_fallback():
    from arena.llm import LLMError

    agent, _ = agent_with([LLMError("down")])
    state = position()
    assert agent.choose_action(state) in state.get_legal_actions()
    assert agent.fallback_used


def test_a_single_legal_action_needs_no_call():
    agent, llm = agent_with([])
    state = position()
    state = dataclasses.replace(state, team=[state.active_pokemon], available_actions=None)
    state.active_pokemon.moves = state.active_pokemon.moves[:1]
    assert len(state.get_legal_actions()) == 1
    assert agent.choose_action(state) == state.get_legal_actions()[0]
    assert llm.calls == []


def test_tools_mode_answers_a_calculator_call_then_chooses():
    call = json.dumps({"tool": "damage_calc", "attacker": "Gengar", "defender": "Alakazam", "move": "shadowball"})
    agent, llm = agent_with([call, '{"action": 1}'], tools="tools")
    state = position()
    assert agent.choose_action(state) == state.get_legal_actions()[0]
    assert len(llm.calls) == 2
    first, second = llm.calls[0].messages, llm.calls[1].messages
    assert "damage_calc" in first[0]["content"] and "Damage calculator" not in first[1]["content"]
    assert "Tool result: Gengar -> Alakazam" in second[-1]["content"]


def test_a_tool_call_in_precomputed_mode_is_not_an_answer():
    call = json.dumps({"tool": "damage_calc", "attacker": "Gengar", "defender": "Alakazam"})
    agent, _ = agent_with([call, call])
    assert agent.choose_action(position()) in position().get_legal_actions()
    assert agent.fallback_used


def test_tool_calls_are_capped_and_a_fifth_counts_as_a_bad_answer():
    call = json.dumps({"tool": "damage_calc", "attacker": "Gengar", "defender": "Alakazam"})
    agent, llm = agent_with([call] * 5 + ['{"action": 1}'], tools="tools")
    state = position()
    assert agent.choose_action(state) == state.get_legal_actions()[0]
    assert len(llm.calls) == 6 and "not valid" in llm.calls[-1].messages[-1]["content"]
    agent, llm = agent_with([call] * 20, tools="tools")  # a model that never stops calling cannot loop forever
    assert agent.choose_action(state) in state.get_legal_actions()
    assert agent.fallback_used and len(llm.calls) == 6


def test_damage_tool_matches_the_calculator():
    state = position()
    gengar, alakazam = state.active_pokemon, state.opponent_active
    average = calculate_damage(gengar, alakazam, gengar.moves[0])
    text = run_damage_calc(state, {"attacker": "gengar", "defender": "ALAKAZAM", "move": "shadowball"})
    assert f"{average / 0.925 / 2:.0f}%" in text and "KO in 1" in text  # max roll of 200 max HP
    assert "unknown Pokemon" in run_damage_calc(state, {"attacker": "Mew", "defender": "Alakazam"})
    assert "no known move" in run_damage_calc(state, {"attacker": "Gengar", "defender": "Alakazam", "move": "surf"})


def test_report_covers_both_actives_speed_and_the_bench():
    text = "\n".join(precomputed_report(position()))
    assert "Your attacks" in text and "Their attacks" in text and "you move first" in text
    assert "Bench Clefable attacks" in text and "Their attacks on bench Clefable" in text


def test_short_term_memory_reports_the_last_turn():
    memory = BattleMemory()
    memory.observe(position(turn=1))
    memory.record_action("Move shadowball")
    memory.observe(position(turn=2, our_hp=100, opp_hp=60, last_turn_moves=(("us", "Gengar", "shadowball"), ("opp", "Alakazam", "psychic"))))
    [line] = memory.recent_lines()  # turn 1 has its result; turn 2, the current one, does not
    assert line.startswith("Turn 1: you chose Move shadowball.")
    assert "your Gengar 100% -> 50%" in line and "their Alakazam 90% -> 30%" in line
    assert memory.opp_moves["Alakazam"]["psychic"] == 1


def test_the_prompt_carries_the_battle_log_and_habits():
    agent, llm = agent_with(['{"action": 1}', '{"action": 1}'])
    agent.choose_action(position(turn=1))
    agent.choose_action(position(turn=2, our_hp=100, last_turn_moves=(("opp", "Alakazam", "psychic"),)))
    prompt = llm.calls[1].messages[1]["content"]
    assert "This battle so far:" in prompt and "they Alakazam used psychic" in prompt
    assert "Alakazam has used: psychic x1." in prompt


def test_notes_from_one_battle_reach_the_next_prompt(tmp_path):
    llm = FakeLLM(['{"action": 1}', '{"action": 1}', "Alakazam hits hard first; switch to a Dark type.", '{"action": 1}'])
    agent = PorimonAgent(llm=llm, memory_dir=str(tmp_path), reflect=True)
    agent.reset("b1")
    agent.choose_action(position("b1", turn=1))
    agent.choose_action(position("b1", turn=2, last_turn_moves=(("opp", "Alakazam", "psychic"),)))
    agent.battle_finished("b1", "loss")
    kinds = sorted(n["kind"] for n in NoteStore(tmp_path).all())
    assert kinds == ["lesson", "matchup", "set"]
    agent.reset("b2")
    agent.choose_action(position("b2", turn=1))
    prompt = llm.calls[-1].messages[1]["content"]
    assert "Notes from earlier battles:" in prompt
    assert "Alakazam has had moves psychic" in prompt
    assert "switch to a Dark type" in prompt and "Lesson (lost battle)" in prompt


def test_the_runner_tells_the_agent_how_the_battle_ended(tmp_path):
    from types import SimpleNamespace

    from arena.runner import battle_record

    agent = PorimonAgent(llm=FakeLLM(['{"action": 1}']), memory_dir=str(tmp_path), reflect=False)
    agent.reset("b1")
    agent.choose_action(position("b1"))
    clock = {"decisions": 1, "latency_total_ms": 5.0, "max_decision_ms": 5.0, "timeouts": 0, "random_moves": 0, "errors": 0}
    record = battle_record("b1", "gen9randombattle", SimpleNamespace(name="Porimon", agent=agent), "Alakazam", "win", 9, clock)
    assert record["outcome"] == "win" and "b1" not in agent._pending
    assert {n["kind"] for n in NoteStore(tmp_path).all()} == {"set", "matchup"}


def test_notes_are_not_written_when_the_memory_is_off():
    agent, _ = agent_with(['{"action": 1}'])
    agent.choose_action(position())
    agent.battle_finished("b1", "win")  # must not raise or write anywhere
    assert agent.store is None


def test_a_battle_the_runner_never_closed_is_noted_at_the_next_reset(tmp_path):
    agent = PorimonAgent(llm=FakeLLM(['{"action": 1}']), memory_dir=str(tmp_path), reflect=False)
    agent.reset("b1")
    agent.choose_action(position("b1"))
    agent.reset("b2")
    assert any(n["kind"] == "set" and n["battle"] == "b1" for n in NoteStore(tmp_path).all())


def test_retrieval_matches_by_species_and_skips_other_opponents(tmp_path):
    store = NoteStore(tmp_path)
    store.add([{"kind": "set", "battle": "old", "species": "garchomp", "moves": ["earthquake"]},
               {"kind": "matchup", "battle": "old", "ours": "gengar", "theirs": "garchomp", "result": "lost", "text": "your Gengar vs their Garchomp: lost"}])
    assert store.retrieve(position("new")) == []
    garchomp = dataclasses.replace(position("new"), opponent_active=mon("Garchomp", ("dragon", "ground")))
    lines = store.retrieve(garchomp)
    assert any("earthquake" in line for line in lines) and any("lost" in line for line in lines)
