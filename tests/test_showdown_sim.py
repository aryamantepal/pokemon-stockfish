import copy

import pytest

from arena.fidelity import load_fixture, measure, state_from_dict
from pkmn_engine.action import Action, ActionType
from pkmn_engine.showdown_sim import ShowdownSimEngine, available
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState

pytestmark = pytest.mark.skipif(not available(), reason="needs node and a built Showdown (scripts/setup_showdown.sh)")


def mon(species: str, moves: list, hp: int = 300, item: str = "leftovers", ability: str = None) -> PokemonState:
    return PokemonState(
        species=species, types=("normal",), current_hp=hp, max_hp=300, level=80,
        stats={"hp": 300, "atk": 250, "def": 200, "spa": 200, "spd": 200, "spe": 200},
        moves=[MoveInfo(id=m, name=m, type="normal", base_power=0, accuracy=1.0, category="physical") for m in moves],
        item=item, ability=ability,
    )


def views(team1: list, team2: list, field: BattleField = None) -> tuple:
    field = field or BattleField()
    s1 = BattleState("t", 3, team1[0], team1, team2[0], team2, field)
    s2 = BattleState("t", 3, team2[0], team2, team1[0], team1, field)
    return s1, s2


@pytest.fixture(scope="module")
def engine():
    with ShowdownSimEngine(seed=1) as e:
        yield e


def test_step_is_pure_and_reproducible():
    t = load_fixture()[5]
    s1, s2 = state_from_dict(t["s1"]), state_from_dict(t["s2"])
    a1, a2 = (Action(ActionType(a["type"]), a["choice"], a["terastallize"]) for a in (t["a1"], t["a2"]))
    before = copy.deepcopy((s1, s2))
    with ShowdownSimEngine(seed=7) as e1, ShowdownSimEngine(seed=7) as e2:
        r1, r2 = e1.step(s1, s2, a1, a2), e2.step(s1, s2, a1, a2)
    assert (s1, s2) == before
    assert (r1.state1, r1.state2, r1.first) == (r2.state1, r2.state2, r2.first)
    assert r1.state1.turn_number == s1.turn_number + 1
    assert [p.current_hp for p in r1.state1.team] == t["after1"]  # this turn has no randomness that matters


def test_hidden_opponent_set_is_sampled_and_ko_wins(engine):
    # The opponent view knows one move and no item or ability; the rest is sampled
    s1, s2 = views([mon("garchomp", ["earthquake", "swordsdance"], ability="roughskin")], [mon("tyranitar", ["stoneedge"], hp=1, item="unknown_item")])
    r = engine.step(s1, s2, Action.create_move("earthquake"), Action.create_move("stoneedge"))
    assert r.winner == "p1"
    assert r.state2.active_pokemon.is_fainted and r.state1.opponent_active is r.state2.active_pokemon


def test_forced_switch_is_a_switch_in_only(engine):
    s1, s2 = views([mon("garchomp", ["earthquake"], hp=0), mon("gholdengo", ["shadowball"])], [mon("tyranitar", ["stoneedge"])])
    s1.force_switch = True
    r = engine.step(s1, s2, Action.create_switch("gholdengo"), Action.create_move("stoneedge"))
    assert r.state1.active_pokemon.species == "gholdengo" and not r.state1.force_switch
    assert r.state1.active_pokemon.current_hp == 300 and r.state2.active_pokemon.current_hp == 300


def test_hazards_carry_over(engine):
    field = BattleField(opponent_side_conditions={"stealthrock": 1})
    s1, s2 = views([mon("garchomp", ["swordsdance"])], [mon("tyranitar", ["stoneedge"]), mon("volcarona", ["quiverdance"], item="")], field)
    r = engine.step(s1, s2, Action.create_move("swordsdance"), Action.create_switch("volcarona"))
    assert r.state2.active_pokemon.species == "volcarona"
    assert r.state2.active_pokemon.current_hp == 150  # Stealth Rock: 50% to a 4x-weak Pokémon
    assert r.state1.active_pokemon.boosts["atk"] == 2
    assert r.state2.field.side_conditions == {"stealthrock": 1}


def test_fidelity_runs_with_showdown_sim():
    r = measure(load_fixture()[:20], samples=2, engine="showdown-sim")
    assert r["turns"] == 20 and r["hp"] > 0.5 and r["turns_per_sec"] > 0
