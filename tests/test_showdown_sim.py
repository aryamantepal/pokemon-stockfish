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


def test_terastallized_with_a_lowercase_tera_type(engine):
    # Views carry lowercase types ("ground"); Showdown needs type names ("Ground")
    tera = mon("garchomp", ["terablast"])
    tera.tera_type, tera.terastallized = "ground", True
    s1, s2 = views([tera], [mon("tyranitar", ["stoneedge"])])
    r = engine.step(s1, s2, Action.create_move("terablast"), Action.create_move("stoneedge"))  # a Ground move now
    assert r.state2.active_pokemon.current_hp < 300


def test_no_turn_when_a_side_has_no_known_pokemon_left(engine):
    # The opponent's last revealed Pokémon fainted and its next one is unrevealed
    s1, s2 = views([mon("garchomp", ["earthquake"])], [mon("tyranitar", ["stoneedge"], hp=0)])
    r = engine.step(s1, s2, Action.create_move("earthquake"), Action.create_move("struggle"))
    assert r.winner is None and (r.state1, r.state2) == (s1, s2)


def test_unrevealed_reply_plays_a_sampled_move(engine):
    # Tyranitar has revealed nothing: "unrevealed1" is the first move of its sampled set
    s1, s2 = views([mon("garchomp", ["swordsdance"], hp=300)], [mon("tyranitar", [], item="unknown_item")])
    hp = [engine.step(s1, s2, Action.create_move("swordsdance"), Action.create_move(f"unrevealed{k}")).state1.active_pokemon.current_hp for k in range(1, 5)]
    assert min(hp) < 300  # at least one of a random-battle Tyranitar's four moves deals damage


def test_search_bot_looks_ahead_on_showdown_sim_by_default():
    from agents.v1_search.agent import SearchBot

    bot = SearchBot()
    assert isinstance(bot.engine, ShowdownSimEngine)
    t = load_fixture()[5]
    me, opp = state_from_dict(t["s1"]), state_from_dict(t["s2"])
    me.opponent_active, me.opponent_revealed_team = opp.active_pokemon, opp.team
    action = bot.choose_action(me)
    bot.engine.close()
    assert action in me.get_legal_actions()


def test_split_calls_with_one_seed_match_one_call(engine):
    # A search splits one sample into several calls; the same seed must replay it
    s1, s2 = views(
        [mon("garchomp", ["earthquake", "swordsdance"], ability="roughskin")],
        [mon("tyranitar", ["stoneedge"], item="unknown_item")],
    )
    pairs = [
        (Action.create_move("earthquake"), Action.create_move("stoneedge")),
        (Action.create_move("earthquake"), Action.create_move("unrevealed1")),
        (Action.create_move("swordsdance"), Action.create_move("unrevealed2")),
        (Action.create_move("swordsdance"), Action.create_move("stoneedge")),
    ]

    def hp(results):
        return [(r.state1.active_pokemon.current_hp, r.state2.active_pokemon.current_hp, r.first) for r in results]

    full = hp(engine.step_many(s1, s2, pairs, seed=12345))
    split = hp(engine.step_many(s1, s2, pairs[:2], seed=12345)) + hp(engine.step_many(s1, s2, pairs[2:], seed=12345))
    assert split == full


def test_unrevealed_skips_moves_showdown_does_not_know(engine):
    # "notamove" makes no move slot; unrevealed1..3 are still the three sampled moves
    s1, s2 = views([mon("garchomp", ["swordsdance"])], [mon("tyranitar", ["notamove"], item="unknown_item")])
    pairs = [(Action.create_move("swordsdance"), Action.create_move(f"unrevealed{k}")) for k in range(1, 4)]
    first = {r.first for r in engine.step_many(s1, s2, pairs)}
    assert first <= {"p1", "p2"}  # every reply played a move rather than failing


def test_dead_process_raises_runtime_error():
    s1, s2 = views([mon("garchomp", ["earthquake"])], [mon("tyranitar", ["stoneedge"])])
    e = ShowdownSimEngine(seed=0)
    e.proc.kill()
    e.proc.wait()
    assert not e.alive
    for _ in range(2):  # an empty read, then a broken pipe
        with pytest.raises(RuntimeError):
            e.step(s1, s2, Action.create_move("earthquake"), Action.create_move("stoneedge"))
    e.close()


def test_evaluation_sees_what_the_simulator_sets_up(engine):
    from agents.v1_search.agent import SearchBot

    bot = SearchBot(engine=engine)
    s1, s2 = views([mon("garchomp", ["swordsdance", "stealthrock", "protect"])], [mon("tyranitar", ["protect"]), mon("volcarona", ["protect"], item="")])
    scores = {}
    for move in ("swordsdance", "stealthrock", "protect"):
        r = engine.step(s1, s2, Action.create_move(move), Action.create_move("protect"))
        scores[move] = bot.evaluate_state(r.state1, r.state2)
        if move == "stealthrock":
            assert r.state1.field.opponent_side_conditions == {"stealthrock": 1}
        if move == "swordsdance":
            assert r.state1.active_pokemon.boosts["atk"] == 2
    assert scores["swordsdance"] > scores["protect"]
    assert scores["stealthrock"] > scores["protect"]
