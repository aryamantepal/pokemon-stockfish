"""Tests for running agents on Pokémon Showdown: poke-env state mapping and the adapter."""

import asyncio
import time
from types import SimpleNamespace

import pytest
from poke_env.battle import Field, Move, PokemonType, SideCondition, Status, Weather
from poke_env.player import ForfeitBattleOrder

from arena.round_robin import format_results
from arena.runner import ArenaStatistics, is_fixed_team_format, run_showdown_tournament, showdown_username
from arena.server import is_showdown_running, parse_server_address
from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent, PokeEnvAgentAdapter
from pkmn_engine.state import BattleState, estimate_stat


def fake_mon(species, types, moves=(), stats=None, hp=(100, 100), fraction=None, level=100, **extra):
    """A stand-in for poke_env.battle.Pokemon with the attributes from_poke_env reads."""
    current, maximum = hp
    base = {"hp": 100, "atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 100}
    return SimpleNamespace(
        species=species,
        types=[PokemonType[t.upper()] for t in types],
        moves={m: Move(m, gen=9) for m in moves},
        stats=stats or {k: None for k in base},
        base_stats=extra.pop("base_stats", base),
        current_hp=current,
        max_hp=maximum,
        current_hp_fraction=fraction if fraction is not None else current / maximum,
        fainted=current == 0,
        level=level,
        status=extra.pop("status", None),
        status_counter=extra.pop("status_counter", 0),
        boosts=extra.pop("boosts", {}),
        ability=None,
        item=extra.pop("item", None),
        is_terastallized=extra.pop("is_terastallized", False),
        tera_type=extra.pop("tera_type", None),
        _active_turns=extra.pop("active_turns", 1),
        protect_counter=extra.pop("protect_counter", 0),
    )


def fake_battle(**overrides):
    me = fake_mon(
        "garchomp", ["dragon", "ground"], moves=["earthquake", "dragonclaw", "swordsdance"],
        stats={"hp": 357, "atk": 296, "def": 226, "spa": 176, "spd": 206, "spe": 286}, hp=(300, 357),
        status=Status.BRN, boosts={"atk": 2},
    )
    bench = fake_mon("ironvaliant", ["fairy", "fighting"], moves=["moonblast"],
                     stats={"hp": 290, "atk": 200, "def": 190, "spa": 300, "spd": 230, "spe": 330}, hp=(290, 290))
    opp = fake_mon("kingambit", ["dark", "steel"], moves=["suckerpunch"], hp=(50, 100), level=80,
                   base_stats={"hp": 100, "atk": 135, "def": 120, "spa": 60, "spd": 85, "spe": 50})
    battle = SimpleNamespace(
        battle_tag="battle-gen9randombattle-1",
        turn=7,
        active_pokemon=me,
        team={"p1: Garchomp": me, "p1: Iron Valiant": bench},
        opponent_active_pokemon=opp,
        opponent_team={"p2: Kingambit": opp},
        weather={Weather.SUNNYDAY: 3},
        fields={Field.ELECTRIC_TERRAIN: 2},
        side_conditions={SideCondition.STEALTH_ROCK: 1},
        opponent_side_conditions={},
        # Choice-locked / disabled: only Earthquake is legal this turn
        available_moves=[me.moves["earthquake"]],
        available_switches=[bench],
        can_tera=True,
        force_switch=False,
    )
    for key, value in overrides.items():
        setattr(battle, key, value)
    return battle


def test_from_poke_env_maps_field_and_status():
    state = BattleState.from_poke_env(fake_battle())

    assert state.battle_id == "battle-gen9randombattle-1"
    assert state.turn_number == 7
    assert state.field.weather == "sunnyday"
    assert state.field.terrain == "electricterrain"
    assert state.field.side_conditions == {"stealthrock": 1}
    assert state.active_pokemon.status == "brn"
    assert state.active_pokemon.boosts["atk"] == 2
    assert state.active_pokemon.boosts["spe"] == 0  # missing boosts default to 0
    assert state.active_pokemon.types == ("dragon", "ground")
    assert state.active_pokemon.current_hp == 300 and state.active_pokemon.max_hp == 357
    assert state.active_pokemon in state.team


def test_from_poke_env_carries_turns_out_and_protect_streak():
    me = fake_mon("screamtail", ["fairy", "psychic"], moves=["protect"], hp=(100, 100), active_turns=4, protect_counter=2)
    state = BattleState.from_poke_env(fake_battle(active_pokemon=me, team={"p1: Scream Tail": me}))
    assert (state.active_pokemon.active_turns, state.active_pokemon.protect_counter) == (4, 2)
    assert (state.opponent_active.active_turns, state.opponent_active.protect_counter) == (1, 0)


def test_from_poke_env_estimates_hidden_opponent_stats():
    state = BattleState.from_poke_env(fake_battle())
    opp = state.opponent_active

    # No None stats reach agents: hidden stats are estimated from base stats and level
    assert all(isinstance(v, int) for v in opp.stats.values())
    assert opp.stats["atk"] == estimate_stat(135, 80, "atk")
    # Opponent HP arrives as a percentage; it is rescaled to estimated real HP
    assert opp.max_hp == estimate_stat(100, 80, "hp")
    assert opp.current_hp == round(0.5 * opp.max_hp)
    assert opp.level == 80
    assert state.opponent_revealed_team[0] is opp


def test_from_poke_env_maps_priority_and_inflicted_status():
    mon = fake_mon("rotomwash", ["electric", "water"], moves=["suckerpunch", "thunderwave", "scald", "hydropump"],
                   status=Status.TOX, status_counter=2)
    state = BattleState.from_poke_env(fake_battle(active_pokemon=mon, team={"p1: Rotom": mon}))
    moves = {m.id: m for m in state.active_pokemon.moves}

    assert state.active_pokemon.status_turns == 2
    assert moves["suckerpunch"].priority == 1
    assert (moves["thunderwave"].status, moves["thunderwave"].status_chance) == ("par", 1.0)
    assert (moves["scald"].status, moves["scald"].status_chance) == ("brn", 0.3)
    assert moves["hydropump"].status is None


def test_estimate_stat_matches_random_battle_spread():
    # Garchomp at Lv. 100 with 84 EVs / 31 IVs, neutral nature
    assert estimate_stat(108, 100, "hp") == 2 * 108 + 31 + 21 + 110
    assert estimate_stat(130, 100, "atk") == 2 * 130 + 31 + 21 + 5


def test_legal_actions_come_from_the_server_request():
    state = BattleState.from_poke_env(fake_battle())
    legal = state.get_legal_actions()

    assert Action.create_move("earthquake") in legal
    assert Action.create_move("earthquake", terastallize=True) in legal
    assert Action.create_switch("ironvaliant") in legal
    # Known but not currently available (e.g. Choice-locked) moves are excluded
    assert Action.create_move("dragonclaw") not in legal


def test_server_actions_do_not_leak_into_edited_copies():
    import copy

    state = BattleState.from_poke_env(fake_battle())
    hypothetical = copy.deepcopy(state)
    hypothetical.active_pokemon = hypothetical.team[1]  # "what if Iron Valiant were in?"

    legal = hypothetical.get_legal_actions()
    assert Action.create_move("moonblast") in legal
    assert Action.create_move("earthquake") not in legal
    # The unedited copy still uses the server's list
    assert copy.deepcopy(state).get_legal_actions() == state.get_legal_actions()


def test_forced_switch_has_only_switches():
    state = BattleState.from_poke_env(fake_battle(available_moves=[], force_switch=True, can_tera=False))
    assert state.force_switch
    assert state.get_legal_actions() == [Action.create_switch("ironvaliant")]


class FixedAgent(BaseAgent):
    def __init__(self, action=None, delay=0.0):
        super().__init__("Fixed")
        self.action = action
        self.delay = delay
        self.resets = []

    def reset(self, battle_id):
        self.resets.append(battle_id)

    def choose_action(self, state):
        if self.delay:
            time.sleep(self.delay)
        return self.action


def make_adapter(agent, **kwargs):
    adapter = PokeEnvAgentAdapter(agent, start_listening=False, **kwargs)
    return adapter


def test_action_to_order_matches_moves_switches_and_tera():
    battle = fake_battle()

    order = PokeEnvAgentAdapter.action_to_order(Action.create_move("earthquake", terastallize=True), battle)
    assert order.order is battle.available_moves[0] and order.terastallize

    order = PokeEnvAgentAdapter.action_to_order(Action.create_switch("ironvaliant"), battle)
    assert order.order is battle.available_switches[0]

    assert PokeEnvAgentAdapter.action_to_order(Action.create_move("dragonclaw"), battle) is None
    assert PokeEnvAgentAdapter.action_to_order(Action.create_switch("pikachu"), battle) is None


def test_action_to_order_drops_tera_when_unavailable():
    battle = fake_battle(can_tera=False)
    order = PokeEnvAgentAdapter.action_to_order(Action.create_move("earthquake", terastallize=True), battle)
    assert not order.terastallize


def test_adapter_resets_once_per_battle_and_plays_the_agents_move():
    agent = FixedAgent(Action.create_move("earthquake"))
    adapter = make_adapter(agent)
    battle = fake_battle()

    for _ in range(2):
        order = asyncio.run(adapter.handle_choose_move(battle))
        assert order.order is battle.available_moves[0]
    assert agent.resets == [battle.battle_tag]
    assert adapter.invalid_action_count == 0
    assert len(adapter.turn_latencies_ms) == 2


def test_adapter_replaces_illegal_action_with_a_legal_one():
    adapter = make_adapter(FixedAgent(Action.create_move("dragonclaw")))
    battle = fake_battle()

    order = asyncio.run(adapter.handle_choose_move(battle))
    assert adapter.invalid_action_count == 1
    assert order.order in battle.available_moves + battle.available_switches


def test_adapter_times_out_then_forfeits():
    adapter = make_adapter(
        FixedAgent(Action.create_move("earthquake"), delay=0.2),
        timeout_seconds=0.02,
        max_consecutive_timeouts=2,
    )
    battle = fake_battle()

    first = asyncio.run(adapter.handle_choose_move(battle))
    assert adapter.timeout_count == 1
    assert not isinstance(first, ForfeitBattleOrder)

    second = asyncio.run(adapter.handle_choose_move(battle))
    assert isinstance(second, ForfeitBattleOrder)
    assert adapter.forfeit_count == 1


def test_parse_server_address():
    assert parse_server_address("localhost:8000") == ("localhost", 8000)
    assert parse_server_address("myhost") == ("myhost", 8000)
    assert parse_server_address(":9000") == ("localhost", 9000)
    with pytest.raises(ValueError):
        parse_server_address("myhost:abc")


def test_fixed_team_format_requires_teams():
    from agents.random.agent import RandomBot

    assert is_fixed_team_format("gen9ou") and not is_fixed_team_format("gen9randombattle")
    with pytest.raises(ValueError, match="needs a team"):
        run_showdown_tournament(RandomBot(), RandomBot(), matches=1, battle_format="gen9ou")


def test_cli_rejects_fixed_team_format_without_team(monkeypatch):
    from arena import run

    monkeypatch.setattr("sys.argv", ["arena.run", "--engine", "showdown", "--format", "gen9ou", "--challenger", "random"])
    with pytest.raises(SystemExit):
        run.main()


def test_showdown_username_is_valid():
    name = showdown_username("HeuristicBot-v0 (Tier 0)", "ab1c0")
    assert len(name) <= 18
    assert name.isalnum()
    assert showdown_username("!!!", "x") == "Agentx"


def test_round_robin_table_reads_both_directions():
    stats = ArenaStatistics(
        challenger_name="A", benchmark_name="B", total_matches=10, challenger_wins=7, benchmark_wins=3,
        draws=0, avg_turns=20.0, avg_challenger_latency_ms=1.0, challenger_timeouts=1, benchmark_timeouts=2,
    )
    report = format_results(["a", "b"], {("a", "b"): stats}, "### test")
    assert "| **a** | — | 70% (7/10) |" in report
    assert "| **b** | 30% (3/10) | — |" in report
    assert "| a | 10 | 7 | 70.0% | 1 | 0 | 0 | 0 |" in report
    assert "| b | 10 | 3 | 30.0% | 2 | 0 | 0 | 0 |" in report
    assert "stalled" not in report

    stats.stalled_battles = 1
    assert "1 battle(s) stalled" in format_results(["a", "b"], {("a", "b"): stats}, "### test")


@pytest.mark.skipif(not is_showdown_running(), reason="needs a local Showdown server (scripts/setup_showdown.sh)")
def test_showdown_integration_heuristic_vs_random():
    from agents.random.agent import RandomBot
    from agents.v0_heuristic.agent import HeuristicBot
    stats = run_showdown_tournament(HeuristicBot(), RandomBot(), matches=2, battle_timeout_seconds=120)
    assert stats.total_matches == 2
    assert stats.challenger_wins + stats.benchmark_wins + stats.draws == 2
    assert stats.challenger_forfeits == stats.stalled_battles == 0
    assert stats.challenger_invalid_actions == stats.benchmark_invalid_actions == 0


def test_from_poke_env_carries_the_opponent_team_size():
    assert BattleState.from_poke_env(fake_battle(_team_size={"p1": 6, "p2": 6}, opponent_role="p2")).opponent_team_size == 6
    assert BattleState.from_poke_env(fake_battle()).opponent_team_size is None


def _request_with_tera():
    return {"side": {"pokemon": [
        {"ident": "p1: Iron Valiant", "teraType": "Steel"},
        {"ident": "p1: Garchomp", "teraType": "Fire"},
    ]}}


def test_from_poke_env_reads_our_tera_types_from_the_request(monkeypatch):
    monkeypatch.delenv("POKEMON_IGNORE_OWN_TERA", raising=False)
    state = BattleState.from_poke_env(fake_battle(last_request=_request_with_tera()))
    assert [(m.species, m.tera_type, m.tera_sampled) for m in state.team] == [
        ("garchomp", "fire", False), ("ironvaliant", "steel", False)]
    assert state.opponent_active.tera_type is None


def test_a_tera_type_poke_env_already_knows_is_kept(monkeypatch):
    monkeypatch.delenv("POKEMON_IGNORE_OWN_TERA", raising=False)
    me = fake_mon("garchomp", ["dragon", "ground"], moves=["earthquake"], is_terastallized=True, tera_type=PokemonType.GROUND)
    state = BattleState.from_poke_env(fake_battle(active_pokemon=me, team={"p1: Garchomp": me}, last_request=_request_with_tera()))
    assert state.team[0].tera_type == "ground"


def test_the_env_flag_or_a_missing_request_leaves_our_tera_type_unknown(monkeypatch):
    monkeypatch.setenv("POKEMON_IGNORE_OWN_TERA", "1")
    assert all(m.tera_type is None for m in BattleState.from_poke_env(fake_battle(last_request=_request_with_tera())).team)
    monkeypatch.delenv("POKEMON_IGNORE_OWN_TERA")
    assert all(m.tera_type is None for m in BattleState.from_poke_env(fake_battle()).team)
