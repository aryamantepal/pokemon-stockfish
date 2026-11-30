"""Properties of the damage formula and DeterministicEngine.step (the fast battle model)."""

import copy
import random

import pytest
from hypothesis import assume, given, strategies as st

from pkmn_engine.action import Action
from pkmn_engine.damage_calc import AVG_ROLL, MIN_ROLL, calculate_damage, calculate_stat_with_boost, effective_speed
from pkmn_engine.data.type_chart import TYPE_CHART, get_type_multiplier
from pkmn_engine.deterministic import (RESIDUAL_DIVISOR, DeterministicEngine, apply_residual, apply_status,
                                       battle_winner, link_views)
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState

from prop_strategies import STATUSES, TYPES, actions_for, moves, pokemon, view_pairs

damaging = moves().filter(lambda m: m.category != "status" and m.base_power > 0)


# --- damage_calc ---------------------------------------------------------------------------------

@given(pokemon("a"), pokemon("b"), moves(), st.booleans(), st.integers(0, 2**31))
def test_damage_is_zero_for_status_and_immunities_and_otherwise_at_least_one(att, dfn, move, crit, seed):
    d = calculate_damage(att, dfn, move, crit=crit)
    immune = get_type_multiplier(move.type, dfn.effective_types) == 0.0
    if move.category == "status" or move.base_power <= 0 or immune:
        assert d == 0.0
    else:
        assert d >= 1.0
    rolled = calculate_damage(att, dfn, move, rng=random.Random(seed), crit=crit)
    assert (rolled == 0.0) == (d == 0.0)


@given(pokemon("a"), pokemon("b"), damaging, st.integers(1, 250), st.integers(0, 2**31))
def test_damage_is_monotone_in_base_power(att, dfn, move, extra, seed):
    stronger = copy.copy(move)
    stronger.base_power = move.base_power + extra
    assert calculate_damage(att, dfn, stronger) >= calculate_damage(att, dfn, move)
    assert calculate_damage(att, dfn, stronger, rng=random.Random(seed)) >= calculate_damage(att, dfn, move, rng=random.Random(seed))


@given(pokemon("a"), pokemon("b"), damaging, st.integers(-6, 5))
def test_damage_is_monotone_in_the_attackers_boost_and_the_defenders_drop(att, dfn, move, boost):
    stat_a, stat_d = ("atk", "def") if move.category == "physical" else ("spa", "spd")
    low, high = copy.deepcopy(att), copy.deepcopy(att)
    low.boosts[stat_a], high.boosts[stat_a] = boost, boost + 1
    assert calculate_damage(high, dfn, move) >= calculate_damage(low, dfn, move)
    weak, strong = copy.deepcopy(dfn), copy.deepcopy(dfn)
    weak.boosts[stat_d], strong.boosts[stat_d] = boost, boost + 1
    assert calculate_damage(att, weak, move) >= calculate_damage(att, strong, move)


@given(pokemon("a"), pokemon("b"), damaging)
def test_a_crit_never_does_less_than_a_normal_hit(att, dfn, move):
    assert calculate_damage(att, dfn, move, crit=True) >= calculate_damage(att, dfn, move)


@given(pokemon("a"), pokemon("b"), damaging, st.integers(0, 2**31))
def test_damage_roll_stays_inside_the_roll_band(att, dfn, move, seed):
    base = calculate_damage(att, dfn, move)
    rolled = calculate_damage(att, dfn, move, rng=random.Random(seed))
    assume(base > 2)  # below that the floor of 1 dominates
    assert rolled <= base / AVG_ROLL * 1.0 + 1e-9 and rolled >= base / AVG_ROLL * MIN_ROLL - 1e-9


@given(st.integers(1, 600), st.integers(-30, 30))
def test_stat_stages_clamp_and_are_monotone(base, boost):
    v = calculate_stat_with_boost(base, boost)
    assert base / 4 - 1e-9 <= v <= base * 4 + 1e-9
    assert calculate_stat_with_boost(base, boost + 1) >= v
    assert v == calculate_stat_with_boost(base, max(-6, min(6, boost)))


@given(pokemon("a"))
def test_paralysis_halves_speed_and_nothing_else_does(mon):
    mon.status = None
    base = effective_speed(mon)
    mon.status = "par"
    assert effective_speed(mon) == base * 0.5
    for s in ("brn", "psn", "tox", "slp", "frz"):
        mon.status = s
        assert effective_speed(mon) == base


# --- type chart ------------------------------------------------------------------------------------

@given(st.sampled_from(TYPES), st.lists(st.sampled_from(TYPES), min_size=1, max_size=2))
def test_type_multiplier_is_a_product_over_defending_types_and_in_the_allowed_set(atk, defs):
    m = get_type_multiplier(atk, defs)
    assert m in (0.0, 0.25, 0.5, 1.0, 2.0, 4.0)
    prod = 1.0
    for d in defs:
        prod *= get_type_multiplier(atk, [d])
    assert m == prod
    assert get_type_multiplier(atk.upper(), [d.upper() for d in defs]) == m


# --- DeterministicEngine.step ----------------------------------------------------------------------

def _step(pair, seed, data):
    s1, s2 = pair
    a1, a2 = data.draw(actions_for(s1)), data.draw(actions_for(s2))
    before = copy.deepcopy((s1, s2))
    res = DeterministicEngine(seed=seed).step(s1, s2, a1, a2)
    return s1, s2, a1, a2, before, res


@given(view_pairs(), st.integers(0, 2**31), st.data())
def test_step_is_pure_and_deterministic_per_seed(pair, seed, data):
    s1, s2, a1, a2, before, res = _step(pair, seed, data)
    assert (s1, s2) == before
    again = DeterministicEngine(seed=seed).step(s1, s2, a1, a2)
    assert (again.state1, again.state2, again.winner) == (res.state1, res.state2, res.winner)


@given(view_pairs(), st.integers(0, 2**31), st.data())
def test_step_conserves_teams_and_bounds_hp(pair, seed, data):
    """Team size and species are conserved, HP stays in [0, max], no healing, nobody revives, PP untouched."""
    s1, s2, a1, a2, before, res = _step(pair, seed, data)
    for old, new in ((before[0], res.state1), (before[1], res.state2)):
        assert [p.species for p in new.team] == [p.species for p in old.team]
        for o, n in zip(old.team, new.team):
            assert 0 <= n.current_hp <= max(o.max_hp, o.current_hp) and n.current_hp <= o.current_hp
            assert n.max_hp == o.max_hp
            assert not (o.is_fainted and not n.is_fainted)
            assert [m.current_pp for m in n.moves] == [m.current_pp for m in o.moves]
        assert new.turn_number == max(before[0].turn_number, before[1].turn_number) + 1


@given(view_pairs(), st.integers(0, 2**31), st.data())
def test_status_is_never_overwritten_and_toxic_stage_is_bounded(pair, seed, data):
    s1, s2, a1, a2, before, res = _step(pair, seed, data)
    for old, new in ((before[0], res.state1), (before[1], res.state2)):
        for o, n in zip(old.team, new.team):
            if o.status is not None and n.status is not None:
                assert n.status == o.status
            assert n.status in (None, *STATUSES)
            if n.status == "tox":
                assert 0 <= n.status_turns <= 15 or o.status_turns > 15


@given(view_pairs(), st.integers(0, 2**31), st.data())
def test_step_never_makes_a_fainted_pokemon_active_by_switch(pair, seed, data):
    s1, s2, a1, a2, before, res = _step(pair, seed, data)
    for old, new, act in ((before[0], res.state1, a1), (before[1], res.state2, a2)):
        if act.is_switch and new.active_pokemon is not None and old.active_pokemon is not None:
            if new.active_pokemon.species != old.active_pokemon.species:
                assert not next(p for p in old.team if p.species == new.active_pokemon.species).is_fainted


@given(view_pairs(), st.integers(0, 2**31), st.data())
def test_bug_128_stepped_views_agree_and_have_no_duplicate_active(pair, seed, data):
    """#128 (cc3b2d5): a stepped view listed the opponent's active twice, with stale HP on the bench."""
    s1, s2, a1, a2, before, res = _step(pair, seed, data)
    for view, other in ((res.state1, res.state2), (res.state2, res.state1)):
        assert view.opponent_active is other.active_pokemon
        assert any(p is view.opponent_active for p in view.opponent_revealed_team)
        species = [p.species for p in view.opponent_revealed_team]
        assert len(species) == len(set(species))
        # every roster entry that is on the other side's team is that side's post-turn object
        post = {p.species: p for p in other.team}
        for p in view.opponent_revealed_team:
            if p.species in post:
                assert p is post[p.species]


@given(view_pairs(), st.integers(0, 2**31), st.data())
def test_bug_127_a_winner_needs_both_known_and_unseen_pokemon_gone(pair, seed, data):
    """#127 (24c4811): KOing the last revealed opponent ended the battle while others were unseen."""
    s1, s2, a1, a2, before, res = _step(pair, seed, data)
    unseen1 = (s2.opponent_team_size or 0) > len(res.state1.team)  # p1's team the opponent (s2) has not fully seen
    unseen2 = (s1.opponent_team_size or 0) > len(res.state2.team)
    alive1 = any(not p.is_fainted for p in res.state1.team) or unseen1
    alive2 = any(not p.is_fainted for p in res.state2.team) or unseen2
    expected = None if alive1 and alive2 else "p1" if alive1 else "p2" if alive2 else "draw"
    assert res.winner == expected == battle_winner(res.state1, res.state2)


@given(view_pairs(), st.integers(0, 2**31), st.data())
def test_step_never_raises_on_wild_states(pair, seed, data):
    _step(pair, seed, data)


@given(pokemon("a"), st.sampled_from(["brn", "psn", "tox"]))
def test_residual_never_overkills_past_zero_and_reports_the_loss(mon, status):
    mon.status = status
    hp = mon.current_hp
    lost = apply_residual(mon)
    assert 0 <= mon.current_hp <= hp and lost == hp - mon.current_hp
    assert (lost == 0) == (hp == 0 or mon.current_hp == hp)
    if hp > 0:
        assert lost >= 1  # every residual hurts a live Pokémon by at least 1


@given(pokemon("a"), moves())
def test_apply_status_respects_immunity_and_existing_status(mon, move):
    before = copy.deepcopy(mon)
    applied = apply_status(mon, move)
    if applied:
        assert before.status is None and not before.is_fainted and mon.status == move.status
        assert get_type_multiplier(move.type, before.effective_types) != 0.0
    else:
        assert mon == before


@given(st.integers(0, 3), st.integers(0, 2**31))
def test_sleep_lasts_one_to_three_turns(start_turns, seed):
    e = DeterministicEngine(seed)
    mon = PokemonState("a", ("normal",), 10, 10, status="slp", status_turns=start_turns)
    turns = 0
    while not e.can_move(mon):
        turns += 1
        assert turns <= 3
    assert mon.status is None


@given(st.integers(0, 2**31))
def test_speed_ties_are_a_fair_coin_and_higher_priority_always_wins(seed):
    e = DeterministicEngine(seed)
    a = PokemonState("a", ("normal",), 10, 10)
    b = PokemonState("b", ("normal",), 10, 10)
    assert e.p1_moves_first(a, b, 1, 0) and not e.p1_moves_first(a, b, 0, 1)
    firsts = [e.p1_moves_first(a, b) for _ in range(200)]
    assert 60 < sum(firsts) < 140
    a.stats["spe"] = 200
    assert all(e.p1_moves_first(a, b) for _ in range(20))
