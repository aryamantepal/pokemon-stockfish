"""One property test per fixed bug that can run on the code as it was just before the fix.

These tests import only what existed before each fix (lazily, inside the test), so ``scripts/prefix_check.py`` can
run them against the parent commit and show that each one FAILS there and passes now. docs/invariants.md lists the
bug behind each. The other ``test_bug_*`` tests in this folder need an API the fix introduced.
"""

import copy
import json
import os
import tempfile
import threading
from pathlib import Path

import pytest
from hypothesis import assume, given, settings, strategies as st


def _mon(species="a", types=("normal",), hp=300, **kw):
    from pkmn_engine.state import PokemonState

    return PokemonState(species, types, hp, hp, **kw)


def _move(mid, bp=80, acc=1.0, cat="physical", type_="normal", **kw):
    from pkmn_engine.state import MoveInfo

    return MoveInfo(mid, mid, type_, bp, acc, cat, **kw)


# --- #66 HeuristicBot counted accuracy twice -----------------------------------------------------------------

@given(st.integers(20, 200), st.sampled_from([0.5, 0.7, 0.85, 1.0]), st.integers(20, 200), st.sampled_from([0.5, 0.7, 0.85, 1.0]))
def test_bug_66_heuristic_bot_counts_accuracy_once(bp1, acc1, bp2, acc2):
    from agents.v0_heuristic.agent import HeuristicBot
    from pkmn_engine.damage_calc import calculate_damage
    from pkmn_engine.state import BattleField, BattleState

    me = _mon("me", stats={"atk": 200, "def": 100, "spa": 100, "spd": 100, "spe": 100}, moves=[_move("a", bp1, acc1, type_="fighting"), _move("b", bp2, acc2, type_="fighting")])
    foe = _mon("foe", hp=5000, stats={"atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 200})
    state = BattleState("b", 1, me, [me], foe, [foe], BattleField())
    value = {m.id: calculate_damage(me, foe, m) * m.accuracy for m in me.moves}
    assume(abs(value["a"] - value["b"]) > 1e-6 * max(value.values()))
    assert value[HeuristicBot().choose_action(state).choice] == max(value.values())


def test_bug_66_loader_takes_the_class_defined_in_the_file_not_one_it_imports(tmp_path):
    from arena.runner import load_agent_from_path

    f = tmp_path / "my_agent.py"
    f.write_text("from agents.max_power.agent import MaxPowerBot\n"
                 "from pkmn_engine.agent import BaseAgent\n"
                 "class Mine(BaseAgent):\n"
                 "    def __init__(self):\n        super().__init__('mine')\n"
                 "    def choose_action(self, state):\n        return state.get_legal_actions()[0]\n")
    assert type(load_agent_from_path(str(f))).__name__ == "Mine"


# --- #75 an opponent with unrevealed moves was harmless in the KO race --------------------------------------------

@given(st.sampled_from(["normal", "fire", "water", "grass"]), st.integers(0, 3))
def test_bug_75_an_opponent_with_unrevealed_moves_is_not_harmless_in_the_ko_race(opp_type, revealed):
    from agents.v1_search.agent import SearchBot
    from pkmn_engine.deterministic import DeterministicEngine

    stats = {"atk": 150, "def": 100, "spa": 150, "spd": 100, "spe": 100}
    me = _mon("a", stats=stats, hp=200, moves=[_move("growl", 0, cat="status")])  # cannot hurt anyone
    opp = _mon("b", (opp_type,), hp=200, stats=stats, moves=[_move(f"s{i}", 0, cat="status") for i in range(revealed)])
    assert SearchBot(engine=DeterministicEngine(1))._matchup(me, opp) == -1.0


# --- #114 and #122 PokeChamp's reply parser --------------------------------------------------------------------------

def _attack_state(can_tera=True):
    from pkmn_engine.state import BattleField, BattleState

    me = _mon("a", moves=[_move("shadowball", type_="ghost"), _move("psychic"), _move("psychicnoise")])
    bench = _mon("b")
    return BattleState("b", 1, me, [me, bench], None, [], BattleField(), can_terastallize=can_tera)


@given(st.sampled_from(["", "1. ", "2) ", "- "]), st.sampled_from([" (ghost, 80 BP)", " (no tera)", "!", " now"]))
def test_bug_114_a_move_named_with_extra_words_is_still_found(prefix, suffix):
    from agents.pokechamp.prompts import parse_actions

    got = parse_actions(f"{prefix}shadowball{suffix}", _attack_state(can_tera=False))
    assert [a.choice for a in got] == ["shadowball"]


def test_bug_114_the_longer_of_two_overlapping_names_wins():
    from agents.pokechamp.prompts import parse_actions

    assert [a.choice for a in parse_actions("psychicnoise (special)", _attack_state(can_tera=False))] == ["psychicnoise"]


@given(st.sampled_from(["shadowball", "psychic", "psychicnoise"]))
def test_bug_122_a_bare_move_name_is_the_plain_move_not_the_tera_move(name):
    from agents.pokechamp.prompts import parse_actions

    got = parse_actions(name, _attack_state(can_tera=True))
    assert got and got[0].choice == name and not got[0].terastallize


# --- #118 the LLM budget file shared between processes -------------------------------------------------------------

@settings(max_examples=6)
@given(st.integers(2, 5), st.integers(10, 40))
def test_bug_118_concurrent_adds_lose_nothing_and_leave_no_temp_files(threads, adds):
    from arena.llm import DailyBudget

    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "budget.json"
        budgets = [DailyBudget(path, max_usd=0, max_tokens=0) for _ in range(threads)]

        def work(b):
            for _ in range(adds):
                b.add(0.0, 1)

        ts = [threading.Thread(target=work, args=(b,)) for b in budgets]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert json.loads(path.read_text())["tokens"] == threads * adds
        assert [f for f in os.listdir(d) if f.endswith(".tmp")] == []


# --- #119 a move with unknown PP crashed legal actions ------------------------------------------------------------------

@given(st.booleans())
def test_bug_119_unknown_pp_is_legal_and_zero_pp_is_not(tera):
    from pkmn_engine.state import BattleField, BattleState

    mon = _mon("g", moves=[_move("a", current_pp=None), _move("b", current_pp=0), _move("c", current_pp=5)])
    state = BattleState("b", 1, mon, [mon], None, [], BattleField(), can_terastallize=tera)
    assert {a.choice for a in state.get_legal_actions()} == {"a", "c"}


# --- #128 a stepped view listed the opponent's active twice ------------------------------------------------------------

@given(st.integers(0, 2**31), st.booleans())
def test_bug_128_a_stepped_view_has_one_entry_for_the_opponents_active_and_it_is_the_live_object(seed, revealed_first):
    from pkmn_engine.action import Action
    from pkmn_engine.deterministic import DeterministicEngine
    from pkmn_engine.state import BattleField, BattleState

    a = _mon("a", ("fire",), moves=[_move("tackle", 60)], stats={"hp": 300, "atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 120})
    b = _mon("b", ("water",), moves=[_move("tackle", 60)], stats={"hp": 300, "atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 80})
    seen_b, seen_a = copy.deepcopy(b), copy.deepcopy(a)
    s1 = BattleState("t", 1, a, [a], seen_b, [seen_b], BattleField())
    s2 = BattleState("t", 1, b, [b], seen_a, [seen_a], BattleField())
    r = DeterministicEngine(seed).step(s1, s2, Action.create_move("tackle"), Action.create_move("tackle"))
    for view, other in ((r.state1, r.state2), (r.state2, r.state1)):
        assert [p.species for p in view.opponent_revealed_team].count(other.active_pokemon.species) == 1
        assert view.opponent_active is other.active_pokemon
        assert any(p is view.opponent_active for p in view.opponent_revealed_team)


# --- Showdown simulator bugs (need Node and a built Showdown) -----------------------------------------------------------

def _sd():
    from pkmn_engine.showdown_sim import ShowdownSimEngine, available

    if not available():
        pytest.skip("needs node and a built Showdown")
    return ShowdownSimEngine(seed=3)


def _sd_pair():
    stats = {"hp": 300, "atk": 250, "def": 200, "spa": 200, "spd": 200, "spe": 200}
    a = _mon("garchomp", ("dragon", "ground"), level=80, item="leftovers", ability="pressure", stats=dict(stats),
             moves=[_move("earthquake", 100, type_="ground"), _move("outrage", 120, type_="dragon")])
    b = _mon("tyranitar", ("rock", "dark"), level=80, item="leftovers", ability="pressure", stats=dict(stats),
             moves=[_move("stoneedge", 100, type_="rock"), _move("crunch", 80, type_="dark")])
    return a, b


def test_bug_129_an_opponent_move_with_unknown_pp_is_played_not_defaulted():
    from pkmn_engine.action import Action
    from pkmn_engine.state import BattleField, BattleState

    a, b = _sd_pair()
    b.moves = [_move("growl", 0, cat="status"), _move("stoneedge", 100, type_="rock", current_pp=None)]  # Showdown's default choice is the first move
    a.stats["spe"], b.stats["spe"] = 100, 400
    s1, s2 = BattleState("t", 3, a, [a], b, [b], BattleField()), BattleState("t", 3, b, [b], a, [a], BattleField())
    with _sd() as engine:
        r = engine.step(s1, s2, Action.create_move("outrage"), Action.create_move("stoneedge"))
    assert r.state1.active_pokemon.current_hp < 300, "Tyranitar's Stone Edge, with unknown PP, must be played"


def test_bug_74_a_lowercase_tera_type_does_not_crash_the_simulator():
    from pkmn_engine.action import Action
    from pkmn_engine.state import BattleField, BattleState

    a, b = _sd_pair()
    a.moves.append(_move("terablast", 80, type_="normal", cat="special"))
    a.terastallized, a.tera_type = True, "ground"  # lowercase, as the state holds it
    s1, s2 = BattleState("t", 3, a, [a], b, [b], BattleField()), BattleState("t", 3, b, [b], a, [a], BattleField())
    with _sd() as engine:
        engine.step(s1, s2, Action.create_move("terablast"), Action.create_move("crunch"))
