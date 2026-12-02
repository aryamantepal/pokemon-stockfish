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
from agents.v1_search.agent import (EVAL_WEIGHTS, NOOP_SWITCH_MARGIN, SWEEP_HITS, SearchBot, TERA_COST_EARLY, TERA_COST_LATER,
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


STRESS = ("none", "dropped_stats", "raised_attacks")


@settings(max_examples=120)
@given(battle_states(hp_state="alive", opp_hp_state="alive"), st.sampled_from([0, 1]), st.integers(0, 5), st.integers(1, 700), st.sampled_from(STRESS))
def test_evaluation_is_monotone_in_every_pokemons_hp(state, side, index, drop, stress):
    """TESTED (was two COUNTEREXAMPLES, fixed): more HP never scores lower for us, and more HP on the opponent's side never
    scores higher, for any Pokémon on either side (active or bench), at any stat stage, with raised attacks on either side.
    ``stress`` pushes every Pokémon to -6 in attack, defence, Sp. Atk, Sp. Def and speed, or to +2 in both attacks, which is where
    the two counterexamples were."""
    bot = SearchBot(engine=DeterministicEngine(1))
    opp_view = bot._opponent_view(state)
    for p in state.team + opp_view.team:
        if stress == "dropped_stats":
            p.boosts.update({"atk": -6, "def": -6, "spa": -6, "spd": -6, "spe": -6})
        elif stress == "raised_attacks":
            p.boosts.update({"atk": 2, "spa": 2})
    full, hurt = copy.deepcopy((state, opp_view)), copy.deepcopy((state, opp_view))
    victim = hurt[side].team[index % len(hurt[side].team)]  # a state's active Pokémon is one of its team, so this lowers it too
    victim.current_hp = max(1, victim.current_hp - drop)
    before, after = bot.evaluate_state(*full), bot.evaluate_state(*hurt)
    if side == 0:
        assert before >= after - 1e-9  # we lost HP
    else:
        assert after >= before - 1e-9  # the opponent lost HP


def _minus_six_score(bot: SearchBot, hp: int) -> float:
    me = PokemonState("a", ("normal",), hp, 100, stats={"atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 100},
                      boosts={"atk": -6, "def": -6, "spa": -6, "spd": -6, "spe": -6, "accuracy": 0, "evasion": 0},
                      moves=[MoveInfo("t", "t", "normal", 0, 1.0, "status")])
    foe = PokemonState("f", ("normal",), 100, 100)
    return bot.evaluate_state(BattleState("b", 1, me, [me], foe, [foe], BattleField()),
                              BattleState("b", 1, foe, [foe], me, [me], BattleField()))


def _sweep_threshold_score(bot: SearchBot, hp: int) -> float:
    opp = PokemonState("opp", ("normal",), 300, 300, stats={"atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 100},
                       boosts={"atk": 2, "def": 0, "spa": 0, "spd": 0, "spe": 0, "accuracy": 0, "evasion": 0},
                       moves=[MoveInfo("hit", "hit", "normal", 80, 1.0, "physical")])
    me = PokemonState("me", ("fighting",), hp, 300, stats={"atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 50},
                      moves=[MoveInfo("poke", "poke", "fighting", 10, 1.0, "physical")])
    return bot.evaluate_state(BattleState("b", 1, me, [me], opp, [opp], BattleField()),
                              BattleState("b", 1, opp, [opp], me, [me], BattleField()))


def test_evaluation_does_not_fall_as_hp_rises_when_every_stat_is_at_minus_6():
    """Was COUNTEREXAMPLE 1: BOOST_VALUE x doublings x HP fraction came to -1.2 x HP at -6 in four stats, more than the 1 x HP
    fraction the Pokémon is worth, so full HP scored below half HP. The drop is now floored at BOOST_FLOOR (-1), so HP counts for
    nothing at that point but never against."""
    bot = SearchBot(engine=DeterministicEngine(1))
    scores = [_minus_six_score(bot, hp) for hp in range(1, 101)]
    assert all(b >= a - 1e-12 for a, b in zip(scores, scores[1:]))


def test_evaluation_does_not_fall_as_hp_rises_across_a_sweep_threshold():
    """Was COUNTEREXAMPLE 2: #158's sweep term counted a Pokémon only where the raised attack *newly* KOs it in two hits, so the
    penalty (0.4) switched on as our HP rose past the point where it died in one hit anyway. It now counts every HP up to the
    highest one the boost newly KOs."""
    bot = SearchBot(engine=DeterministicEngine(1))
    scores = [_sweep_threshold_score(bot, hp) for hp in range(1, 301)]
    assert all(b >= a - 1e-12 for a, b in zip(scores, scores[1:]))
    assert scores[0] < scores[-1]  # the sweeper is still priced: a threatened Pokémon scores below an untouched one (no extra credit for HP alone)


def test_the_old_evaluation_flag_keeps_both_counterexamples():
    """``monotone_eval=False`` is the evaluation as it was before the fix, for A/B runs. Remove it, and this test, with the flag."""
    old = SearchBot(engine=DeterministicEngine(1), monotone_eval=False)
    assert _minus_six_score(old, 100) < _minus_six_score(old, 50)
    scores = [_sweep_threshold_score(old, hp) for hp in range(1, 301)]
    assert any(scores[i] < scores[i - 1] - 0.2 for i in range(1, 300))


@settings(max_examples=150)
@given(st.floats(0.05, 400), st.one_of(st.just(0.0), st.floats(0.01, 600)), st.integers(1, 700))
def test_newly_ko_ceiling_is_the_highest_hp_the_raised_attack_newly_knocks_out(boosted, plain, cap):
    """Differential: ``_newly_ko_ceiling`` equals the brute-force definition (the largest HP in 1..cap that ``boosted`` damage
    KOs in SWEEP_HITS hits or fewer while ``plain`` damage needs more). ``tests/formal/test_z3_proofs.py`` proves the arithmetic."""
    def hits(hp, damage):
        return math.ceil(hp / damage) if damage > 0 else math.inf

    newly = [hp for hp in range(1, cap + 1) if hits(hp, boosted) <= SWEEP_HITS and hits(hp, boosted) < hits(hp, plain)]
    assert SearchBot._newly_ko_ceiling(boosted, plain, cap) == (newly[-1] if newly else 0)
