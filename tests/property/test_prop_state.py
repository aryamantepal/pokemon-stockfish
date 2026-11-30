"""Properties of Action, BattleState.get_legal_actions, clone_state and the stat estimates.

Tests named ``test_bug_<PR>_*`` pin a bug that was fixed once (docs/invariants.md has the table).
"""

import copy

from hypothesis import given, strategies as st

from pkmn_engine.action import Action, ActionType
from pkmn_engine.bosses import calculate_stats
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState, clone_state, estimate_stat

from prop_strategies import battle_states, moves, pokemon, teams


# --- Action -----------------------------------------------------------------------------------

@given(st.text(max_size=20), st.booleans())
def test_create_move_is_normalised_and_idempotent(name, tera):
    a = Action.create_move(name, terastallize=tera)
    assert a.choice == a.choice.strip().lower() and " " not in a.choice
    assert Action.create_move(a.choice, terastallize=tera) == a
    assert a.is_move and not a.is_switch


@given(st.one_of(st.text(max_size=20), st.integers(0, 6)))
def test_create_switch_never_terastallizes_and_is_idempotent(ident):
    a = Action.create_switch(ident)
    assert a.is_switch and not a.terastallize and a.choice == a.choice.strip().lower()
    assert Action.create_switch(a.choice) == a


# --- get_legal_actions ---------------------------------------------------------------------------

@given(battle_states())
def test_legal_actions_are_well_formed(state):
    """Never a switch to a fainted or active Pokémon, never a duplicate, never a Tera we cannot use."""
    legal = state.get_legal_actions()
    assert len(legal) == len(set(legal))
    by_species = {p.species: p for p in state.team}
    for a in legal:
        assert isinstance(a, Action)
        if a.is_switch:
            target = by_species[a.choice]
            assert not target.is_fainted and target is not state.active_pokemon
            assert not a.terastallize
        elif a.terastallize:
            assert state.can_terastallize and state.active_pokemon is not None and not state.active_pokemon.terastallized


@given(battle_states(hp_state="alive", min_moves=1))
def test_a_live_active_with_any_move_or_switch_always_has_an_action(state):
    """Never empty when a move is required (a live active) unless it has no usable move and no bench: then Struggle."""
    state.force_switch = False
    legal = state.get_legal_actions()
    assert legal


@given(battle_states(hp_state="alive"))
def test_struggle_only_when_nothing_else_is_possible(state):
    state.force_switch = False
    legal = state.get_legal_actions()
    if any(a.choice == "struggle" for a in legal):
        assert len(legal) == 1
        assert not any(m.current_pp is None or m.current_pp > 0 for m in state.active_pokemon.moves)
        assert all(p.is_fainted or p is state.active_pokemon for p in state.team)


@given(battle_states(), st.data())
def test_forced_switch_offers_only_switches(state, data):
    state.force_switch = True
    legal = state.get_legal_actions()
    assert all(a.is_switch for a in legal)
    live_bench = [p for p in state.team if not p.is_fainted and p != state.active_pokemon]
    assert len(legal) == len(live_bench)




@given(battle_states(hp_state="alive"))
def test_derived_legal_actions_do_not_depend_on_stale_server_actions(state):
    """A copied-and-edited hypothetical falls back to deriving its own options (``_request_key``)."""
    state.force_switch = False
    state.available_actions = [Action.create_move("zzz")]
    state.available_actions_key = state._request_key()
    assert [a.choice for a in state.get_legal_actions()] == ["zzz"]
    edited = copy.deepcopy(state)
    edited.active_pokemon.current_hp = max(1, edited.active_pokemon.current_hp - 1) if edited.active_pokemon.current_hp > 1 else edited.active_pokemon.current_hp
    if edited._request_key() != state.available_actions_key:
        assert "zzz" not in [a.choice for a in edited.get_legal_actions()]


# --- clone_state (#146) -----------------------------------------------------------------------

@given(battle_states(allow_no_active=True))
def test_clone_state_equals_deepcopy(state):
    """#146 (8df241f) replaced deepcopy with clone_state in the simulators: it must be equal to deepcopy."""
    state.available_actions = [Action.create_move("x")]
    assert clone_state(state) == copy.deepcopy(state)


@given(battle_states(allow_no_active=True))
def test_clone_state_keeps_aliasing_and_shares_nothing_mutable(state):
    c = clone_state(state)
    if c.active_pokemon is not None:
        assert any(p is c.active_pokemon for p in c.team)
    if c.opponent_active is not None and state.opponent_active in state.opponent_revealed_team:
        assert any(p is c.opponent_active for p in c.opponent_revealed_team)
    originals = {id(p) for p in [*state.team, *state.opponent_revealed_team, state.active_pokemon, state.opponent_active]}
    cloned = [*c.team, *c.opponent_revealed_team, c.active_pokemon, c.opponent_active]
    assert all(id(p) not in originals for p in cloned if p is not None)
    for p, q in zip(state.team, c.team):
        assert p.stats is not q.stats and p.boosts is not q.boosts and p.moves is not q.moves
        assert all(m is not n for m, n in zip(p.moves, q.moves))
    assert c.field is not state.field and c.field.side_conditions is not state.field.side_conditions


@given(battle_states(), st.integers(0, 100))
def test_mutating_a_clone_leaves_the_original_alone(state, hp):
    before = copy.deepcopy(state)
    c = clone_state(state)
    for p in c.team:
        p.current_hp, p.status = hp, "par"
        p.boosts["atk"] = 6
        p.moves.clear()
    c.field.side_conditions["spikes"] = 3
    assert state == before


# --- stat estimates ------------------------------------------------------------------------------

@given(st.integers(1, 255), st.integers(1, 100), st.sampled_from(["hp", "atk", "def", "spa", "spd", "spe"]))
def test_estimate_stat_is_the_random_battle_stat_formula(base, level, stat):
    """The opponent-stat estimate is the Gen 3+ formula with 31 IVs, 84 EVs and a neutral nature."""
    base_stats = dict.fromkeys(["hp", "atk", "def", "spa", "spd", "spe"], base)
    ivs, evs = dict.fromkeys(base_stats, 31), dict.fromkeys(base_stats, 84)
    assert estimate_stat(base, level, stat) == calculate_stats(base_stats, level, ivs, evs)[stat]


@given(st.integers(1, 254), st.integers(1, 100), st.sampled_from(["hp", "atk"]))
def test_estimate_stat_is_monotone_in_base_and_positive(base, level, stat):
    assert estimate_stat(base + 1, level, stat) >= estimate_stat(base, level, stat) >= 1


@given(pokemon("pikachu"))
def test_hp_fraction_in_unit_interval_and_fainted_iff_no_hp(mon):
    assert 0.0 <= mon.hp_fraction <= 1.0
    assert mon.is_fainted == (mon.current_hp <= 0)
    assert (mon.hp_fraction == 0.0) == mon.is_fainted


# --- from_poke_env (#49): the first live battle found it crashing on weather, Tera and opponent stats -----------------------

import types as _types


def _fake_pokemon(own, hp_fraction, max_hp, level, have_stats, status, fainted):
    stats = {k: 100 + i for i, k in enumerate(["atk", "def", "spa", "spd", "spe"])} if have_stats else None
    move = _types.SimpleNamespace(id="tackle", type=_types.SimpleNamespace(name="NORMAL"), base_power=40, accuracy=1.0,
                                  category=_types.SimpleNamespace(name="PHYSICAL"), current_pp=None, max_pp=56, priority=0,
                                  status=None, secondary=[])
    return _types.SimpleNamespace(
        species="garchomp", level=level, stats=stats, base_stats={k: 90 for k in ["hp", "atk", "def", "spa", "spd", "spe"]},
        max_hp=max_hp if own else None, current_hp=round(hp_fraction * max_hp) if own else None,
        current_hp_fraction=hp_fraction, fainted=fainted, boosts={"atk": 1}, status=status, status_counter=0,
        moves={"tackle": move}, ability="roughskin", item="" , is_terastallized=False, tera_type=None,
        types=[_types.SimpleNamespace(name="DRAGON"), None], _active_turns=1, protect_counter=0)


@given(st.booleans(), st.floats(0, 1), st.integers(1, 700), st.one_of(st.none(), st.integers(1, 100)), st.booleans(),
       st.one_of(st.none(), st.sampled_from(["BRN", "PAR"])), st.booleans())
def test_bug_49_from_poke_env_conversion_is_total_and_bounded(own, frac, max_hp, level, have_stats, status, fainted):
    """#49 (794e5fa): opponent stats were None and HP a percentage, which crashed the damage calc."""
    from pkmn_engine.state import _pokemon_from_poke_env

    p = _fake_pokemon(own, frac, max_hp, level, have_stats, _types.SimpleNamespace(name=status) if status else None, fainted)
    m = _pokemon_from_poke_env(p, own=own)
    assert 0 <= m.current_hp <= m.max_hp and m.max_hp >= 1
    assert all(isinstance(v, int) and v >= 1 for v in m.stats.values())
    assert m.level == (level or 100) and m.types == ("dragon",)
    assert not own or m.current_hp == p.current_hp
    assert own or (not fainted or m.current_hp == 0)
