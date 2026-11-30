"""Properties of the agents: the choice is always legal, and the rules each bot is documented to follow."""

import copy
import math
import random

import pytest
from hypothesis import assume, given, settings, strategies as st

from agents.max_power.agent import MaxPowerBot
from agents.pokechamp_nollm.agent import PokeChampNoLLM
from agents.random.agent import RandomBot
from agents.v0_heuristic.agent import HeuristicBot
from agents.v1_search.agent import (EVAL_WEIGHTS, NOOP_SWITCH_MARGIN, SearchBot, TERA_COST_EARLY, TERA_COST_LATER,
                                    tera_cost)
from pkmn_engine.action import Action
from pkmn_engine.damage_calc import calculate_damage
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState

from prop_strategies import battle_states, pokemon

import arena.runner as runner


def legal_or_struggle(state, action):
    legal = state.get_legal_actions()
    return action in legal if legal else action == Action.create_move("struggle")


@given(battle_states(allow_no_active=True), st.integers(0, 2**31))
def test_reference_bots_always_choose_a_legal_action(state, seed):
    random.seed(seed)
    for bot in (RandomBot(), MaxPowerBot(), HeuristicBot()):
        assert legal_or_struggle(state, bot.choose_action(copy.deepcopy(state))), bot.name


@settings(max_examples=12)
@given(battle_states(allow_no_active=True, pp="usable"), st.integers(0, 2**31))
def test_searchbot_always_chooses_a_legal_action_on_the_fast_sim(state, seed):
    """#72 (a36d153): 32-46 errors a series came from a state with no opponent reply (its active fainted)."""
    bot = SearchBot(engine=DeterministicEngine(seed), budget_ms=30, max_samples=2)
    assert legal_or_struggle(state, bot.choose_action(copy.deepcopy(state)))


@settings(max_examples=4)
@given(battle_states(hp_state="alive", opp_hp_state="any", pp="usable"), st.integers(0, 2**31))
def test_the_pokechamp_search_without_an_llm_chooses_a_legal_action(state, seed):
    bot = PokeChampNoLLM()
    bot._engine = DeterministicEngine(seed)
    assert legal_or_struggle(state, bot.choose_action(copy.deepcopy(state)))


# --- HeuristicBot: accuracy is applied once (#66) ---------------------------------------------------



# --- MaxPowerBot -----------------------------------------------------------------------------------

@given(battle_states(hp_state="alive", pp="usable"))
def test_max_power_picks_a_move_of_the_highest_base_power_then_accuracy(state):
    state.force_switch = False
    chosen = MaxPowerBot().choose_action(state)
    legal = state.get_legal_actions()
    assume(any(a.is_move and a.choice != "struggle" for a in legal))
    assert chosen.is_move
    by_id = {m.id: m for m in state.active_pokemon.moves}
    best = max(((by_id[a.choice].base_power, by_id[a.choice].accuracy) for a in legal if a.is_move and a.choice in by_id))
    assert (by_id[chosen.choice].base_power, by_id[chosen.choice].accuracy) == best


# --- SearchBot's selection and evaluation ------------------------------------------------------------

keys = st.lists(st.sampled_from(["m1", "m2", "m3"]), unique=True, min_size=1, max_size=3)


@given(keys, st.lists(st.sampled_from(["x", "y"]), unique=True, max_size=2), st.data(), st.integers(1, 12))
def test_pick_charges_tera_and_returns_the_best_adjusted_action(moves_, switches, data, turn):
    values = {}
    for m in moves_:
        values[Action.create_move(m)] = data.draw(st.floats(-3, 3))
        if data.draw(st.booleans()):
            values[Action.create_move(m, terastallize=True)] = data.draw(st.floats(-3, 3))
    for s in switches:
        values[Action.create_switch(s)] = data.draw(st.floats(-3, 3))
    chosen = SearchBot._pick(values, turn)
    assert chosen in values
    cost = tera_cost(turn)
    adjusted = {a: v - (cost if a.terastallize else 0.0) for a, v in values.items()}
    plain_moves = [v for a, v in values.items() if a.is_move and not a.terastallize]
    noop = len(plain_moves) > 1 and any(a.is_switch for a in values) and max(plain_moves) - min(plain_moves) < 1e-9
    if not noop:
        assert adjusted[chosen] == max(adjusted.values())


@given(st.floats(-2, 2), st.integers(1, 12))
def test_bug_85_tera_is_not_spent_for_a_gain_below_its_cost(value, turn):
    """#85 (5852735): SearchBot Terastallized in every battle because holding Tera was free."""
    cost = tera_cost(turn)
    plain, tera = Action.create_move("tackle"), Action.create_move("tackle", terastallize=True)
    assert SearchBot._pick({plain: value, tera: value + cost * 0.99}, turn) == plain
    assert SearchBot._pick({plain: value, tera: value + cost * 1.01 + 1e-9}, turn) == tera
    assert tera_cost(1) == tera_cost(2) == TERA_COST_EARLY > tera_cost(3) == tera_cost(40) == TERA_COST_LATER > 0


@given(st.floats(-1, 1), st.floats(0, 5))
def test_bug_111_a_switch_beats_a_turn_where_every_move_is_a_no_op(base, gap):
    """#111 (dd98f11): when every move scored the same, the first one won the tie even with a good switch."""
    moves_ = {Action.create_move("a"): base, Action.create_move("b"): base}
    sw = Action.create_switch("x")
    moves_[sw] = base - NOOP_SWITCH_MARGIN + (NOOP_SWITCH_MARGIN * 0.5 if gap < 2.5 else -NOOP_SWITCH_MARGIN - 1)
    chosen = SearchBot._pick(moves_, 5)
    assert chosen == (sw if gap < 2.5 else Action.create_move("a"))


def attacker(types, moves_, **kw):
    return PokemonState("a", types, 200, 200, stats={"atk": 150, "def": 100, "spa": 150, "spd": 100, "spe": 100}, moves=moves_, **kw)


@given(st.sampled_from(["normal", "fire", "water", "grass"]), st.integers(0, 3))
def test_bug_75_an_opponent_with_unrevealed_moves_is_not_harmless_in_the_ko_race(opp_type, revealed):
    """#75 (802b039): the KO race used only revealed moves, so an opponent that had not attacked could never win it."""
    me = attacker(("normal",), [MoveInfo("growl", "growl", "normal", 0, 1.0, "status")])  # I cannot hurt anyone
    status_only = [MoveInfo(f"s{i}", "s", "normal", 0, 1.0, "status") for i in range(revealed)]
    opp = attacker((opp_type,), status_only)
    bot = SearchBot(engine=DeterministicEngine(1))
    if revealed < 4:
        assert bot._turns_to_ko(opp, me, __import__("agents.v1_search.agent", fromlist=["_guessed_moves"])._guessed_moves(opp)) < math.inf
        assert bot._matchup(me, opp) == -1.0
    else:
        assert bot._matchup(me, opp) == 0.0  # nobody can hurt anybody


@given(battle_states(hp_state="alive"), st.integers(0, 6))
def test_bug_158_a_raised_attack_never_lowers_its_own_side_evaluation(state, boost):
    """#158 (d5fb890): +2 attackers were priced at 0.15 of a Pokémon. Raising our attack must never score worse."""
    bot = SearchBot(engine=DeterministicEngine(1))
    opp_view = bot._opponent_view(state)
    low, high = copy.deepcopy(state), copy.deepcopy(state)
    low.active_pokemon.boosts["atk"] = low.active_pokemon.boosts["spa"] = 0
    high.active_pokemon.boosts["atk"] = high.active_pokemon.boosts["spa"] = boost
    assert bot.evaluate_state(high, opp_view) >= bot.evaluate_state(low, opp_view) - 1e-9


@given(battle_states(hp_state="alive"))
def test_sweep_value_zero_gives_the_old_evaluation_and_a_raised_attack_is_priced_only_with_it(state):
    state.active_pokemon.boosts["atk"] = state.active_pokemon.boosts["spa"] = 4
    new, old = SearchBot(engine=DeterministicEngine(1)), SearchBot(engine=DeterministicEngine(1), sweep_value=0)
    opp_view = new._opponent_view(state)
    for p in opp_view.team:
        p.boosts.update({"atk": 0, "spa": 0})  # the opponent's own raised attack would be priced against us
    assert new.evaluate_state(state, opp_view) >= old.evaluate_state(state, opp_view) - 1e-9
    assert old._sweep_value(state.active_pokemon, opp_view.team) == 0.0


@settings(max_examples=40)
@given(battle_states(hp_state="alive"), st.integers(1, 100))
def test_evaluation_is_monotone_in_our_hp_when_boosts_are_not_extreme(state, drop):
    """TESTED for every stat stage >= -3 and no raised opposing attack. (Below -3 the boost term scales with HP, and a raised
    opposing attack adds a threshold term: see the two counterexamples below.)"""
    mon = state.active_pokemon
    mon.boosts.update({k: max(v, -3) for k, v in mon.boosts.items()})
    bot = SearchBot(engine=DeterministicEngine(1))
    opp_view = bot._opponent_view(state)
    for p in opp_view.team:
        p.boosts.update({"atk": 0, "spa": 0})  # a raised opposing attack makes this non-monotone: see the second counterexample
    hurt = copy.deepcopy(state)
    hurt.active_pokemon.current_hp = max(1, mon.current_hp - drop)
    hurt.team = [hurt.active_pokemon if p.species == mon.species else p for p in hurt.team]
    assert bot.evaluate_state(state, opp_view) >= bot.evaluate_state(hurt, opp_view) - 1e-9


def test_counterexample_evaluation_prefers_less_hp_when_every_stat_is_at_minus_6():
    """COUNTEREXAMPLE (found by the property above, pinned): BOOST_VALUE x doublings x hp_fraction is -1.2 x hp at -6
    attack, defence, Sp. Def and speed, more than the +1 x hp_fraction the Pokémon is worth, so a Pokémon at full HP scores
    below the same Pokémon at half HP. A drawback of the evaluation, not fixed here: changing it would change SearchBot's and
    Arceus's play and needs an A/B run first."""
    def mon(hp):
        return PokemonState("a", ("normal",), hp, 100, stats={"atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 100},
                            boosts={"atk": -6, "def": -6, "spa": -6, "spd": -6, "spe": -6, "accuracy": 0, "evasion": 0},
                            moves=[MoveInfo("t", "t", "normal", 0, 1.0, "status")])
    bot = SearchBot(engine=DeterministicEngine(1))
    foe = PokemonState("f", ("normal",), 100, 100)

    def score(hp):
        me = mon(hp)
        return bot.evaluate_state(BattleState("b", 1, me, [me], foe, [foe], BattleField()),
                                  BattleState("b", 1, foe, [foe], me, [me], BattleField()))

    assert score(100) < score(50)


# --- loader (#66) ------------------------------------------------------------------------------------



def test_counterexample_evaluation_drops_when_our_hp_rises_across_a_sweep_threshold():
    """COUNTEREXAMPLE (found by the property above, pinned): #158's sweep term charges a side for each of its Pokémon the
    opponent's raised attack *newly* KOs in two hits or fewer. Where one extra HP moves a Pokémon from "dies in one hit
    anyway" to "dies in two hits only because of the boost", the penalty (0.4) outweighs the HP gained, so more HP scores
    lower. Not fixed here: it changes SearchBot's and Arceus's play and needs an A/B run first."""
    bot = SearchBot(engine=DeterministicEngine(1))
    opp = PokemonState("opp", ("normal",), 300, 300, stats={"atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 100},
                       boosts={"atk": 2, "def": 0, "spa": 0, "spd": 0, "spe": 0, "accuracy": 0, "evasion": 0},
                       moves=[MoveInfo("hit", "hit", "normal", 80, 1.0, "physical")])

    def score(hp):
        me = PokemonState("me", ("fighting",), hp, 300, stats={"atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 50},
                          moves=[MoveInfo("poke", "poke", "fighting", 10, 1.0, "physical")])
        return bot.evaluate_state(BattleState("b", 1, me, [me], opp, [opp], BattleField()),
                                  BattleState("b", 1, opp, [opp], me, [me], BattleField()))

    scores = [score(hp) for hp in range(1, 301)]
    assert any(scores[i] < scores[i - 1] - 0.2 for i in range(1, 300))
