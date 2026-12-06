"""Move order as evidence about the opponent's set (pkmn_engine/speed_evidence.py, the sampler in showdown_sim.js)."""

from types import SimpleNamespace

import pytest

from agents.arceus.agent import Arceus
from pkmn_engine.showdown_sim import ShowdownSimEngine, available
from pkmn_engine.speed_evidence import SpeedObs, SpeedTracker, effective_speed
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState, estimate_stat, _last_turn_moves


def move(id_: str, category: str = "physical", priority: int = 0) -> MoveInfo:
    return MoveInfo(id=id_, name=id_, type="normal", base_power=80, accuracy=1.0, category=category, priority=priority)


def mon(species: str, spe: int, moves=("tackle",), **fields) -> PokemonState:
    return PokemonState(
        species=species, types=("normal",), current_hp=300, max_hp=300, level=80,
        stats={"hp": 300, "atk": 200, "def": 200, "spa": 200, "spd": 200, "spe": spe},
        moves=[move(m) for m in moves], **fields,
    )


def decision(turn: int, ours: PokemonState, opp: PokemonState, last=(), **fields) -> BattleState:
    return BattleState("t", turn, ours, [ours], opp, [opp], BattleField(), last_turn_moves=tuple(last), **fields)


def test_effective_speed_counts_boosts_paralysis_scarf_tailwind_and_weather_abilities():
    m = mon("a", 200, boosts={"atk": 0, "def": 0, "spa": 0, "spd": 0, "spe": 1, "accuracy": 0, "evasion": 0})
    assert effective_speed(m, False, None, None) == 300
    m.status, m.item = "par", "choicescarf"
    assert effective_speed(m, True, None, None) == 200 * 1.5 * 0.5 * 1.5 * 2
    m.item, m.ability, m.status = None, "swiftswim", None
    assert effective_speed(m, False, "raindance", None) == 600
    assert effective_speed(m, False, "sunnyday", None) == 300


def test_a_turn_with_two_plain_attacks_becomes_an_observation():
    ours, opp = mon("garchomp", 250), mon("flygon", 220, ["earthquake"])
    t = SpeedTracker()
    t.update(decision(4, ours, opp))
    state = decision(5, ours, opp, [("opp", "flygon", "earthquake"), ("us", "garchomp", "tackle")])
    t.update(state)
    assert t.obs["flygon"] == [SpeedObs(250, 1.0, None, None, opp_first=True)]
    assert state.opponent_revealed_team[0].speed_obs == tuple(t.obs["flygon"])


@pytest.mark.parametrize("why, last, opp_moves, fields", [
    ("a status move", [("us", "garchomp", "tackle"), ("opp", "flygon", "toxic")], ["toxic"], {}),
    ("a priority move", [("opp", "flygon", "extremespeed"), ("us", "garchomp", "tackle")], ["extremespeed"], {}),
    ("only one side moved", [("us", "garchomp", "tackle")], ["earthquake"], {}),
    ("another Pokémon moved", [("us", "garchomp", "tackle"), ("opp", "gliscor", "earthquake")], ["earthquake"], {}),
])
def test_a_turn_whose_order_may_not_be_speed_is_skipped(why, last, opp_moves, fields):
    ours, opp = mon("garchomp", 250), mon("flygon", 220, opp_moves)
    if "priority" in why:
        opp.moves[0].priority = 2
    if "status" in why:
        opp.moves[0].category = "status"
    t = SpeedTracker()
    t.update(decision(4, ours, opp))
    t.update(decision(5, ours, opp, last))
    assert t.obs == {}


def test_trick_room_and_a_forced_switch_do_not_make_observations():
    ours, opp = mon("garchomp", 250), mon("flygon", 220, ["earthquake"])
    last = [("us", "garchomp", "tackle"), ("opp", "flygon", "earthquake")]
    t = SpeedTracker()
    t.update(decision(4, ours, opp, trick_room=True))
    t.update(decision(5, ours, opp, last))
    assert t.obs == {}
    t.update(decision(6, ours, opp))
    t.update(decision(6, ours, opp, force_switch=True))  # a replacement: the turn-6 snapshot stays
    t.update(decision(7, ours, opp, last))
    assert len(t.obs["flygon"]) == 1


def test_last_turn_moves_reads_poke_env_events():
    players = {"p1a: Garchomp": "garchomp", "p2a: Flygon": "flygon"}
    battle = SimpleNamespace(
        player_role="p1", get_pokemon=lambda ident: SimpleNamespace(species=players[ident]),
        _replay_data=[
            ["", "turn", "3"],
            ["", "move", "p1a: Garchomp", "Earthquake", "p2a: Flygon"], ["", "-damage", "p2a: Flygon", "50/100"],
            ["", "turn", "4"],
            ["", "move", "p2a: Flygon", "U-turn", "p1a: Garchomp"],
            ["", "move", "p1a: Garchomp", "Earthquake", "p2a: Flygon"],
            ["", "move", "p2a: Flygon", "Earthquake", "p1a: Garchomp", "[from]lockedmove"],
            ["", "turn", "5"],
        ])
    assert _last_turn_moves(battle) == (("opp", "flygon", "uturn"), ("us", "garchomp", "earthquake"))
    assert _last_turn_moves(SimpleNamespace(_replay_data=[["", "turn", "1"]])) == ()


def test_arceus_feeds_the_tracker_and_ends_a_battle_with_a_clean_slate():
    agent = Arceus()
    assert not agent.speed_beliefs  # off by default (#140: no measured change)
    agent.speed_beliefs = True
    agent.speed_tracker.obs["flygon"] = [SpeedObs(1, 1, None, None, True)]
    agent.reset("t")
    assert agent.speed_tracker.obs == {}


needs_showdown = pytest.mark.skipif(not available(), reason="needs node and a built Showdown (scripts/setup_showdown.sh)")
SPE = estimate_stat(100, 80, "spe")  # Flygon: base speed 100


def scarf_share(engine, obs, n=200) -> float:
    flygon = PokemonState(species="flygon", types=("ground", "dragon"), current_hp=300, max_hp=300, level=80,
                          stats={"hp": 300, "atk": 200, "def": 200, "spa": 200, "spd": 200, "spe": SPE},
                          moves=[move("earthquake")], item="unknown_item", speed_obs=tuple(obs))
    drawn = [engine.sample_sets([flygon])[0] for _ in range(n)]
    return sum(s.item == "choicescarf" for s in drawn) / n


@needs_showdown
def test_moving_first_against_a_faster_pokemon_is_evidence_of_a_choice_scarf():
    with ShowdownSimEngine(seed=5) as engine:
        prior = scarf_share(engine, [])
        outspeeding_us = SpeedObs(ours=SPE * 1.2, theirs=1.0, weather=None, terrain=None, opp_first=True)
        slower_than_us = SpeedObs(ours=SPE * 1.2, theirs=1.0, weather=None, terrain=None, opp_first=False)
        beaten = SpeedObs(ours=SPE * 0.9, theirs=1.0, weather=None, terrain=None, opp_first=True)
        assert 0.1 < prior < 0.5
        assert scarf_share(engine, [outspeeding_us]) == 1.0
        assert scarf_share(engine, [slower_than_us]) == 0.0
        assert abs(scarf_share(engine, [beaten]) - prior) < 0.15  # no set is ruled out
        stats = engine.sampler_stats()["sample"]
        assert stats["speedSeen"] == 600 and stats["speedFiltered"] == 600


@needs_showdown
def test_boosts_and_paralysis_enter_the_opponents_speed():
    with ShowdownSimEngine(seed=6) as engine:
        # Flygon at +1 (x1.5) outspeeds a Pokémon 1.2 times its base speed with no scarf
        plus_one = SpeedObs(ours=SPE * 1.2, theirs=1.5, weather=None, terrain=None, opp_first=True)
        assert abs(scarf_share(engine, [plus_one]) - scarf_share(engine, [])) < 0.15
        # Paralysed, it can only have moved first against something slower than half its speed
        paralysed = SpeedObs(ours=SPE * 0.4, theirs=0.5, weather=None, terrain=None, opp_first=True)
        assert abs(scarf_share(engine, [paralysed]) - scarf_share(engine, [])) < 0.15


@needs_showdown
def test_evidence_no_set_can_explain_is_dropped():
    with ShowdownSimEngine(seed=7) as engine:
        impossible = SpeedObs(ours=SPE * 3, theirs=1.0, weather=None, terrain=None, opp_first=True)
        assert abs(scarf_share(engine, [impossible]) - scarf_share(engine, [])) < 0.15
        stats = engine.sampler_stats()["sample"]
        assert stats["speedSeen"] == 200 and stats["speedFiltered"] == 0
