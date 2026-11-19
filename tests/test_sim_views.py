"""Both views a lookahead step returns agree with each other (#125), on every engine.

Each side's opponent active and its revealed roster have to be the post-turn Pokémon, or a leaf
prompt shows the same opponent twice with different HP.
"""

import copy
import re

import pytest

from agents.pokechamp import prompts, search
from agents.pokechamp.fake_llm import FakeLLM
from pkmn_engine.action import Action
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine import showdown_sim
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState

MOVES = {
    "tackle": MoveInfo(id="tackle", name="Tackle", type="normal", base_power=40, accuracy=1.0, category="physical"),
    "crunch": MoveInfo(id="crunch", name="Crunch", type="dark", base_power=80, accuracy=1.0, category="physical"),
    "flamethrower": MoveInfo(id="flamethrower", name="Flamethrower", type="fire", base_power=90, accuracy=1.0, category="special"),
}
TYPES = {"garchomp": ("dragon", "ground"), "tyranitar": ("rock", "dark"), "volcarona": ("bug", "fire"), "kingambit": ("dark", "steel")}


def mon(species: str, move: str, hp: int = 300) -> PokemonState:
    return PokemonState(
        species=species, types=TYPES[species], current_hp=hp, max_hp=300, level=80,
        stats={"hp": 300, "atk": 250, "def": 200, "spa": 200, "spd": 200, "spe": 200},
        moves=[copy.deepcopy(MOVES[move])], item="leftovers",
    )


def position(opp_hp: int = 300, known_bench: bool = True):
    """Garchomp against Tyranitar. The opponent also has Volcarona, which we know of if ``known_bench``,
    and Kingambit, which we never see."""
    garchomp = mon("garchomp", "tackle")
    tyranitar, volcarona, kingambit = mon("tyranitar", "crunch", hp=opp_hp), mon("volcarona", "flamethrower"), mon("kingambit", "crunch")
    known = [copy.deepcopy(tyranitar)] + ([copy.deepcopy(volcarona)] if known_bench else [])
    s1 = BattleState("t", 3, garchomp, [garchomp], known[0], known, BattleField())
    s2 = BattleState("t", 3, tyranitar, [tyranitar, volcarona, kingambit], copy.deepcopy(garchomp), [copy.deepcopy(garchomp)], BattleField())
    s2.opponent_active = s2.opponent_revealed_team[0]
    return s1, s2


@pytest.fixture(params=["fast", "showdown"])
def engine(request):
    if request.param == "fast":
        yield DeterministicEngine(seed=3)
        return
    if not showdown_sim.available():
        pytest.skip("needs node and a built Showdown (scripts/setup_showdown.sh)")
    with showdown_sim.ShowdownSimEngine(seed=3) as e:
        yield e


def step(engine, s1, s2, ours: Action, theirs: Action):
    before = copy.deepcopy((s1, s2))
    result = engine.step(s1, s2, ours, theirs)
    assert (s1, s2) == before  # the engine's inputs are left as they were
    return result


def assert_agrees(view: BattleState, other: BattleState, known_before: list):
    """``view``'s picture of the other side matches ``other`` after the turn, and names only Pokémon it had
    seen or that came out this turn."""
    roster = view.opponent_revealed_team
    species = [p.species for p in roster]
    assert len(set(species)) == len(species)
    assert set(species) <= set(known_before) | {other.active_pokemon.species}
    assert any(p is view.opponent_active for p in roster)
    assert view.opponent_active.species == other.active_pokemon.species
    theirs = {p.species: p for p in other.team}
    for p in roster:
        q = theirs[p.species]
        assert (p.current_hp, p.is_fainted, p.status, p.boosts) == (q.current_hp, q.is_fainted, q.status, q.boosts)


def assert_both_agree(result, s1, s2):
    assert_agrees(result.state1, result.state2, [p.species for p in s1.opponent_revealed_team])
    assert_agrees(result.state2, result.state1, [p.species for p in s2.opponent_revealed_team])


def opponent_lines(text: str) -> dict:
    """The opponent's active, bench and fainted species in a ``describe`` text, with the HP shown for each."""
    found = {}
    for label in ("active", "bench"):
        line = next((l for l in text.splitlines() if l.startswith(f"Opponent {label}: ")), "")
        found[label] = re.findall(r"(\w+) \([\w/]+\) (\d+)/300 HP", line)
    line = next((l for l in text.splitlines() if l.startswith("Opponent fainted: ")), "")
    found["fainted"] = line.removeprefix("Opponent fainted: ").split(", ") if line else []
    return found


def test_nonterminal_damage(engine):
    s1, s2 = position()
    r = step(engine, s1, s2, Action.create_move("tackle"), Action.create_move("crunch"))
    assert r.winner is None
    assert r.state2.active_pokemon.current_hp < 300 and r.state1.active_pokemon.current_hp < 300
    assert_both_agree(r, s1, s2)
    shown = opponent_lines(prompts.describe(r.state1))
    assert shown["active"] == [("tyranitar", str(r.state2.active_pokemon.current_hp))]
    assert shown["bench"] == [("volcarona", "300")]


def test_ko_with_a_known_teammate_left(engine):
    s1, s2 = position(opp_hp=1)
    r = step(engine, s1, s2, Action.create_move("tackle"), Action.create_move("crunch"))
    assert r.winner is None and r.state2.active_pokemon.is_fainted and r.state2.force_switch
    assert_both_agree(r, s1, s2)
    shown = opponent_lines(prompts.describe(r.state1))
    assert shown["active"] == [("tyranitar", "0")]
    assert shown["bench"] == [("volcarona", "300")]
    assert shown["fainted"] == ["tyranitar"]


def test_switch(engine):
    s1, s2 = position()
    r = step(engine, s1, s2, Action.create_move("tackle"), Action.create_switch("volcarona"))
    assert r.state2.active_pokemon.species == "volcarona" and r.state2.active_pokemon.current_hp < 300
    assert_both_agree(r, s1, s2)
    shown = opponent_lines(prompts.describe(r.state1))
    assert shown["active"] == [("volcarona", str(r.state2.active_pokemon.current_hp))]
    assert shown["bench"] == [("tyranitar", "300")]


def test_a_switch_in_we_had_not_seen_joins_the_roster_and_nothing_else_does(engine):
    s1, s2 = position(known_bench=False)
    r = step(engine, s1, s2, Action.create_move("tackle"), Action.create_move("crunch"))
    assert [p.species for p in r.state1.opponent_revealed_team] == ["tyranitar"]
    r = step(engine, s1, s2, Action.create_move("tackle"), Action.create_switch("volcarona"))
    assert [p.species for p in r.state1.opponent_revealed_team] == ["tyranitar", "volcarona"]
    assert_both_agree(r, s1, s2)


def test_a_second_turn_steps_from_consistent_views(engine):
    s1, s2 = position()
    r = step(engine, s1, s2, Action.create_move("tackle"), Action.create_switch("volcarona"))
    r = step(engine, r.state1, r.state2, Action.create_move("tackle"), Action.create_switch("tyranitar"))
    assert_both_agree(r, r.state1, r.state2)
    assert len(r.state1.opponent_revealed_team) == 2


@pytest.mark.parametrize("opp_hp", [300, 1])
def test_leaf_prompts_show_each_opponent_once_with_its_hp_after_the_turn(engine, opp_hp):
    def reply(messages):
        ask = messages[-1]["content"].lower()
        if "most likely to choose" in ask:
            return "crunch\nvolcarona"
        if "score how likely" in ask:
            return "50"
        return "tackle"

    s1, _ = position(opp_hp=opp_hp)
    llm = FakeLLM(reply)
    search.minimax(s1, 1, search.llm_roles(llm), engine)
    leaves = [c.messages[-1]["content"] for c in llm.calls if c.meta["role"] == "evaluate"]
    assert leaves
    for text in leaves:
        shown = opponent_lines(text)
        (active, hp), = shown["active"]
        bench = [species for species, _ in shown["bench"]]
        assert active not in bench and len(set(bench)) == len(bench)
        if int(hp) == 0:
            assert active in shown["fainted"]
        if active == "tyranitar":
            assert int(hp) < opp_hp or opp_hp == 1 and hp == "0"
        else:
            assert ("tyranitar", str(opp_hp)) in shown["bench"] or opp_hp == 1
