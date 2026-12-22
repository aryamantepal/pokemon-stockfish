import logging
import random
import time

import pytest

from agents.random.agent import RandomBot
from agents.v1_search.agent import (
    NOOP_SWITCH_MARGIN, PAIR_SAMPLE_CAP_S, RETIME_EVERY, TERA_COST_EARLY, TERA_COST_LATER, SearchBot, tera_cost,
)
from arena.runner import run_tournament
from pkmn_engine.action import Action
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState

STATS = {"hp": 200, "atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 100}


def mon(species, types, hp=200, spe=100, moves=(), status=None):
    return PokemonState(
        species=species, types=types, current_hp=hp, max_hp=200, status=status,
        stats={**STATS, "spe": spe}, moves=list(moves),
    )


def move(id, type, power=80, category="special"):
    return MoveInfo(id=id, name=id, type=type, base_power=power, accuracy=1.0, category=category)


def battle(me, opp, bench=()):
    return BattleState("b1", 1, me, [me, *bench], opp, [opp], BattleField())


def test_search_bot_evaluation_function():
    bot = SearchBot(engine=DeterministicEngine(seed=42))
    p1 = PokemonState(species="Mon1", types=("normal",), current_hp=100, max_hp=100)
    p2 = PokemonState(species="Mon2", types=("normal",), current_hp=50, max_hp=100)

    s1 = BattleState("b1", 1, p1, [p1], p2, [p2], BattleField())
    s2 = BattleState("b1", 1, p2, [p2], p1, [p1], BattleField())

    score = bot.evaluate_state(s1, s2)
    # P1 has full HP, P2 has 50% HP -> positive score for P1
    assert score > 0


def test_evaluation_counts_status():
    bot = SearchBot(engine=DeterministicEngine(seed=42))
    me, opp = mon("Mon1", ("normal",)), mon("Mon2", ("normal",))
    healthy = bot.evaluate_state(battle(me, opp), battle(opp, me))
    me.status = "tox"
    assert bot.evaluate_state(battle(me, opp), battle(opp, me)) < healthy


def _score(me, opp, bench=(), opp_bench=(), field=None):
    bot = SearchBot(engine=DeterministicEngine(seed=42))
    field = field or BattleField()
    mine = BattleState("b1", 1, me, [me, *bench], opp, [opp, *opp_bench], field)
    theirs = BattleState("b1", 1, opp, [opp, *opp_bench], me, [me, *bench], field)
    return bot.evaluate_state(mine, theirs)


def test_boosts_are_worth_less_per_stage_the_further_they_go():
    me = mon("Mon1", ("normal",), moves=[move("surf", "water")])
    values = []
    for stage in (0, 2, 4, 6):
        me.boosts["spa"] = stage
        values.append(SearchBot._boost_value(me))
    assert values[0] == 0.0 < values[1] < values[2] < values[3]
    assert values[2] - values[1] > values[3] - values[2]  # +2 to +4 is worth more than +4 to +6
    me.boosts["spa"] = -2
    assert SearchBot._boost_value(me) == -values[1]


def test_boosts_count_the_stat_the_pokemon_attacks_with():
    physical = mon("Mon1", ("normal",), moves=[move("tackle", "normal", category="physical")])
    physical.boosts["spa"] = 6
    assert SearchBot._boost_value(physical) == 0.0
    physical.boosts["atk"] = 2
    assert SearchBot._boost_value(physical) > 0.0
    unknown = mon("Mon2", ("normal",))  # no attacks revealed: its higher stat
    unknown.stats["spa"] = 150
    unknown.boosts["spa"] = 2
    assert SearchBot._boost_value(unknown) > 0.0
    unknown.boosts.update(spa=0, atk=2)
    assert SearchBot._boost_value(unknown) == 0.0
    for stat in ("def", "spd", "spe"):
        unknown.boosts[stat] = 2
    assert SearchBot._boost_value(unknown) > 0.0


def test_evaluation_counts_boosts_for_each_side():
    me, opp = mon("Mon1", ("normal",), moves=[move("surf", "water")]), mon("Mon2", ("normal",), moves=[move("surf", "water")])
    base = _score(me, opp)
    me.boosts["spd"] = 2
    assert _score(me, opp) > base
    me.boosts["spd"] = 0
    opp.boosts["spd"] = 2
    assert _score(me, opp) < base


def test_evaluation_scales_boosts_by_hp_and_drops_them_on_a_faint():
    me, opp = mon("Mon1", ("normal",), moves=[move("surf", "water")]), mon("Mon2", ("normal",))
    me.boosts.update(spa=2, spe=2)
    full = SearchBot._boost_value(me)
    me.current_hp = 100
    assert 0 < SearchBot._boost_value(me) == full / 2
    me.current_hp = 0
    assert SearchBot._boost_value(me) == 0.0


def test_evaluation_charges_entry_hazards_to_the_side_they_are_on():
    me, opp = mon("Mon1", ("normal",)), mon("Mon2", ("normal",))
    bench, opp_bench = [mon("Mon3", ("normal",))], [mon("Mon4", ("normal",))]
    clean = _score(me, opp, bench, opp_bench)
    mine = BattleField(side_conditions={"stealthrock": 1})
    theirs = BattleField(opponent_side_conditions={"stealthrock": 1})
    assert _score(me, opp, bench, opp_bench, mine) < clean < _score(me, opp, bench, opp_bench, theirs)
    layers = [_score(me, opp, bench, opp_bench, BattleField(side_conditions={"spikes": n})) for n in (1, 2, 3)]
    assert clean > layers[0] > layers[1] > layers[2]


def test_hazards_hit_the_bench_pokemon_that_are_left():
    me, opp = mon("Mon1", ("normal",)), mon("Mon2", ("normal",))
    field = BattleField(side_conditions={"stealthrock": 1})
    alone = _score(me, opp, field=field)
    assert alone == _score(me, opp)  # nothing on the bench to hurt
    fainted = mon("Mon3", ("normal",), hp=0)
    assert _score(me, opp, [fainted], field=field) == _score(me, opp, [fainted])
    assert _score(me, opp, [mon("Mon4", ("normal",))], field=field) < _score(me, opp, [mon("Mon4", ("normal",))])


def test_hazard_cost_depends_on_the_pokemon_switching_in():
    rocks, spikes = {"stealthrock": 1}, {"spikes": 1}
    cost = SearchBot._hazard_cost
    neutral = cost(rocks, mon("A", ("normal",)))
    assert neutral == 1 / 8
    assert cost(rocks, mon("B", ("fire", "flying"))) == 4 * neutral  # Stealth Rock follows type effectiveness
    assert cost(rocks, mon("C", ("fighting", "steel"))) == neutral / 4
    flier = mon("D", ("flying",))
    assert cost(spikes, flier) == 0.0 and cost({"toxicspikes": 1, "stickyweb": 1}, flier) == 0.0
    assert cost(spikes, mon("E", ("normal",))) == neutral  # one layer of Spikes is 1/8
    assert cost({"spikes": 3}, mon("E", ("normal",))) == 2 * neutral
    levitator = mon("F", ("normal",))
    levitator.ability = "levitate"
    assert cost(spikes, levitator) == 0.0
    boots = mon("H", ("normal",))
    boots.item = "heavydutyboots"
    assert cost({**rocks, **spikes, "toxicspikes": 2, "stickyweb": 1}, boots) == 0.0
    guard = mon("I", ("normal",))
    guard.ability = "magicguard"
    assert cost({**rocks, **spikes}, guard) == 0.0
    assert cost({"toxicspikes": 2}, mon("J", ("normal",))) > cost({"toxicspikes": 1}, mon("J", ("normal",)))
    for immune in (mon("K", ("poison",)), mon("L", ("steel",)), mon("M", ("normal",), status="brn")):
        assert cost({"toxicspikes": 2}, immune) == 0.0


def test_hazards_on_a_side_with_unrevealed_pokemon_count_the_whole_team():
    me, opp = mon("Mon1", ("normal",)), mon("Mon2", ("normal",))
    bench = [mon(f"B{k}", ("normal",)) for k in range(5)]
    field = BattleField(opponent_side_conditions={"stealthrock": 1})
    gain = _score(me, opp, bench, field=field) - _score(me, opp, bench)
    assert gain > 0  # five opposing Pokémon we haven't seen are hit too
    known = _score(me, opp, bench, [mon(f"O{k}", ("normal",)) for k in range(5)], field) - _score(me, opp, bench, [mon(f"O{k}", ("normal",)) for k in range(5)])
    assert abs(gain - known) < 1e-9


def test_search_bot_chooses_lethal_move():
    bot = SearchBot(engine=DeterministicEngine(seed=42))
    attacker = PokemonState(
        species="Gengar",
        types=("ghost",),
        current_hp=200,
        max_hp=200,
        stats={"hp": 200, "atk": 100, "def": 100, "spa": 350, "spd": 100, "spe": 300},
        moves=[
            MoveInfo(id="shadowball", name="Shadow Ball", type="ghost", base_power=80, accuracy=1.0, category="special"),
            MoveInfo(id="tackle", name="Tackle", type="normal", base_power=40, accuracy=1.0, category="physical"),
        ],
    )
    defender = PokemonState(
        species="Alakazam",
        types=("psychic",),
        current_hp=40,  # 1 Shadow Ball knocks it out
        max_hp=200,
        stats={"hp": 200, "atk": 100, "def": 100, "spa": 300, "spd": 100, "spe": 250},
        moves=[MoveInfo(id="psychic", name="Psychic", type="psychic", base_power=90, accuracy=1.0, category="special")],
    )

    state = BattleState(
        battle_id="b-search",
        turn_number=1,
        active_pokemon=attacker,
        team=[attacker],
        opponent_active=defender,
        opponent_revealed_team=[defender],
        field=BattleField(),
    )

    t0 = time.perf_counter()
    action = bot.choose_action(state)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert elapsed_ms < bot.budget_ms + 50.0
    assert action.choice == "shadowball"  # Picks decisive winning move


def test_injected_engine_is_sampled_several_times_per_branch():
    class CountingEngine(DeterministicEngine):
        calls = 0

        def step(self, *args):
            CountingEngine.calls += 1
            return super().step(*args)

    me = mon("Pikachu", ("electric",), moves=[move("thunderbolt", "electric")])
    opp = mon("Squirtle", ("water",), moves=[move("surf", "water")])
    bot = SearchBot(engine=CountingEngine(seed=0), max_samples=5)
    assert bot.choose_action(battle(me, opp)).choice == "thunderbolt"
    assert CountingEngine.calls == 5  # one action x one reply x five samples


def test_search_stays_within_budget_with_a_slow_engine():
    class SlowEngine(DeterministicEngine):
        def step(self, *args):
            time.sleep(0.01)
            return super().step(*args)

    me = mon("Pikachu", ("electric",), moves=[move("thunderbolt", "electric"), move("quickattack", "normal", 40)])
    opp = mon("Squirtle", ("water",), moves=[move("surf", "water")])
    bot = SearchBot(engine=SlowEngine(seed=0), budget_ms=100.0)
    t0 = time.perf_counter()
    action = bot.choose_action(battle(me, opp, bench=[mon("Onix", ("rock", "ground"))]))
    assert (time.perf_counter() - t0) * 1000.0 < 150.0
    assert action in battle(me, opp, bench=[mon("Onix", ("rock", "ground"))]).get_legal_actions()


def test_forced_switch_picks_the_better_matchup():
    fainted = mon("Pikachu", ("electric",), hp=0)
    grass = mon("Bulbasaur", ("grass",), moves=[move("gigadrain", "grass", 75)])
    fire = mon("Charmander", ("fire",), moves=[move("ember", "fire", 40)])
    opp = mon("Squirtle", ("water",), moves=[move("surf", "water", 90)])
    state = BattleState("b1", 3, fainted, [fainted, fire, grass], opp, [opp], BattleField(), force_switch=True)
    assert SearchBot(engine=DeterministicEngine(seed=42)).choose_action(state).choice == "bulbasaur"


def test_forced_switch_pays_for_the_hazards_it_switches_into():
    fainted = mon("Pikachu", ("electric",), hp=0)
    attack = [move("tackle", "normal", 60, "physical")]
    weak = mon("Charizard", ("fire", "flying"), moves=attack)  # 4x weak to Stealth Rock
    sturdy = mon("Snorlax", ("normal",), moves=attack)
    opp = mon("Rattata", ("normal",), moves=attack)
    field = BattleField(side_conditions={"stealthrock": 1})
    state = BattleState("b1", 3, fainted, [fainted, weak, sturdy], opp, [opp], field, force_switch=True)
    assert SearchBot(engine=DeterministicEngine(seed=42)).choose_action(state).choice == "snorlax"


def test_forced_switch_when_both_actives_fainted():
    fainted, bench = mon("Pikachu", ("electric",), hp=0), mon("Bulbasaur", ("grass",), moves=[move("gigadrain", "grass")])
    opp = mon("Squirtle", ("water",), hp=0, moves=[move("surf", "water")])
    state = BattleState("b1", 3, fainted, [fainted, bench], opp, [opp], BattleField(), force_switch=True)
    assert SearchBot(engine=DeterministicEngine(seed=42)).choose_action(state).choice == "bulbasaur"


def test_unrevealed_opponent_moves_are_guessed_from_its_types():
    opp = mon("Charmander", ("fire",))
    guessed = SearchBot._with_guessed_moves(opp)
    assert [m.type for m in guessed.moves] == ["fire"] and not opp.moves


def test_opponent_view_without_a_revealed_team():
    opp = mon("Charmander", ("fire",))
    state = BattleState("b1", 1, mon("Bulbasaur", ("grass",)), [], opp, [], BattleField())
    view = SearchBot(engine=DeterministicEngine(seed=42))._opponent_view(state)
    assert len(view.team) == 1 and view.active_pokemon is view.team[0]


def test_search_bot_vs_random_bot():
    searcher = SearchBot(engine=DeterministicEngine(seed=42))
    random_bot = RandomBot()

    random.seed(0)  # RandomBot draws from the global RNG
    stats = run_tournament(searcher, random_bot, matches=10, seed=0)
    assert stats.total_matches == 10
    assert stats.challenger_wins > stats.benchmark_wins
    assert stats.challenger_timeouts == 0


def test_engine_that_fills_hidden_info_gets_unrevealed_replies_not_guesses():
    class FillingEngine(DeterministicEngine):
        fills_hidden_info = True
        replies = set()

        def step(self, s1, s2, a1, a2):
            assert all(not m.id.startswith("guess") for m in s2.active_pokemon.moves)
            FillingEngine.replies.add(a2.choice)
            return super().step(s1, s2, a1, a2)

    me = mon("Pikachu", ("electric",), moves=[move("thunderbolt", "electric")])
    opp = mon("Squirtle", ("water",), moves=[move("surf", "water")])
    SearchBot(engine=FillingEngine(seed=0), max_samples=1).choose_action(battle(me, opp))
    assert FillingEngine.replies == {"surf", "unrevealed1", "unrevealed2", "unrevealed3"}


def test_failing_engine_falls_back_to_the_fast_sim():
    class BrokenEngine:
        fills_hidden_info = True

        def step_many(self, *args):
            raise RuntimeError()  # even with no message

    me = mon("Pikachu", ("electric",), moves=[move("thunderbolt", "electric"), move("tackle", "normal", 40, "physical")])
    opp = mon("Squirtle", ("water",), moves=[move("surf", "water")])
    assert SearchBot(engine=BrokenEngine()).choose_action(battle(me, opp)).choice == "thunderbolt"


class ShowdownLikeEngine(DeterministicEngine):
    """Plays like the fast sim but looks like ShowdownSimEngine to SearchBot."""
    fills_hidden_info = True
    alive = True
    pair_seconds = 0.0
    calls = 0

    def step_many(self, s1, s2, pairs):
        type(self).calls += 1
        time.sleep(self.pair_seconds * len(pairs))
        return [self.step(s1, s2, a1, a2) for a1, a2 in pairs]


def test_unrevealed_replies_replace_struggle():
    seen = set()

    class Recording(ShowdownLikeEngine):
        def step(self, s1, s2, a1, a2):
            seen.add(a2.choice)
            return super().step(s1, s2, a1, a2)

    me = mon("Pikachu", ("electric",), moves=[move("thunderbolt", "electric")])
    SearchBot(engine=Recording(seed=0), max_samples=1).choose_action(battle(me, mon("Squirtle", ("water",))))
    assert seen == {"unrevealed1", "unrevealed2", "unrevealed3", "unrevealed4"}


def test_dead_engine_and_unknown_opponent_use_the_fast_sim():
    me = mon("Pikachu", ("electric",), moves=[move("thunderbolt", "electric")])
    opp = mon("Squirtle", ("water",), moves=[move("surf", "water")])
    dead = ShowdownLikeEngine(seed=0)
    dead.alive, ShowdownLikeEngine.calls = False, 0
    assert SearchBot(engine=dead).choose_action(battle(me, opp)).choice == "thunderbolt"
    # The opponent's only known Pokémon fainted and its next one is unrevealed
    fainted = mon("Squirtle", ("water",), hp=0)
    SearchBot(engine=ShowdownLikeEngine(seed=0)).choose_action(battle(me, fainted))
    assert ShowdownLikeEngine.calls == 0


def test_too_slow_engine_falls_back_within_the_deadline():
    me = mon("Pikachu", ("electric",), moves=[move("thunderbolt", "electric"), move("tackle", "normal", 40, "physical")])
    opp = mon("Squirtle", ("water",), moves=[move("surf", "water")])
    slow = ShowdownLikeEngine(seed=0)
    slow.pair_seconds = 0.05  # 10 pairs a round: 500 ms
    bot = SearchBot(engine=slow, budget_ms=100.0)
    bot.choose_action(battle(me, opp))  # learns the cost from one (slow) round
    t0 = time.perf_counter()
    assert bot.choose_action(battle(me, opp)).choice == "thunderbolt"
    assert time.perf_counter() - t0 < 0.15


def test_one_stalled_round_does_not_shut_off_the_lookahead():
    """A round timed across a stall (a paused process: 640,000 ms a pair) is clamped, and the estimate is
    re-timed within RETIME_EVERY decisions, so the lookahead comes back instead of ratcheting off."""
    me = mon("Pikachu", ("electric",), moves=[move("thunderbolt", "electric"), move("tackle", "normal", 40, "physical")])
    opp = mon("Squirtle", ("water",), moves=[move("surf", "water")])
    bot = SearchBot(engine=ShowdownLikeEngine(seed=0), budget_ms=250)
    bot.choose_action(battle(me, opp))
    normal = bot._pair_seconds
    assert 0 < normal < 0.01 and not bot.fallbacks
    bot._time_sample(640.0)  # the stall
    assert bot._pair_seconds == PAIR_SAMPLE_CAP_S
    ShowdownLikeEngine.calls = 0
    for _ in range(RETIME_EVERY):
        bot.choose_action(battle(me, opp))
    assert bot.fallbacks == {"too_slow": RETIME_EVERY - 1}
    assert ShowdownLikeEngine.calls >= 2  # the re-timing probe, then the rounds it let through
    assert bot._pair_seconds < 0.01
    for _ in range(10):
        bot.choose_action(battle(me, opp))
    assert bot.fallbacks == {"too_slow": RETIME_EVERY - 1}
    assert bot._pair_seconds < 2 * normal + 0.001


def test_one_slowish_round_does_not_move_the_estimate_but_an_overrun_does():
    bot = SearchBot(engine=ShowdownLikeEngine(seed=0))
    for _ in range(3):
        bot._time_sample(0.002, 50)
    bot._time_sample(0.006, 50)  # 300 ms: slow, but inside the clock
    assert bot._pair_seconds == 0.002
    bot._time_sample(0.009, 50)  # 450 ms: the next round must not start blind
    assert bot._pair_seconds == 0.009
    bot._time_sample(0.003, 50)  # the rounds before the overrun no longer count
    assert bot._pair_seconds == pytest.approx(0.006)


def test_re_timing_uses_fewer_pairs_the_slower_the_estimate():
    sizes = []

    class Recording(ShowdownLikeEngine):
        def step_many(self, s1, s2, pairs, **kwargs):
            sizes.append(len(pairs))
            return super().step_many(s1, s2, pairs)

    me = mon("Pikachu", ("electric",), moves=[move(f"m{k}", "electric") for k in range(4)])
    opp = mon("Squirtle", ("water",), moves=[move("surf", "water")])  # 4 x 4 pairs
    for estimate, probe in ((0.02, 7), (0.3, 4)):
        bot = SearchBot(engine=Recording(seed=0), max_samples=1)
        bot._pair_seconds, bot._skipped_rounds = estimate, RETIME_EVERY - 1
        sizes.clear()
        bot.choose_action(battle(me, opp))
        assert sizes == [probe, 16]  # the re-timing, then the full round it lets through


def test_warm_up_plays_full_rounds_and_sets_the_estimate(monkeypatch):
    from agents.v1_search import agent as agent_mod

    monkeypatch.setattr(agent_mod, "WARM_UP_ROUNDS", 7)
    sizes = []

    class Recording(ShowdownLikeEngine):
        def step_many(self, s1, s2, pairs, **kwargs):
            sizes.append(len(pairs))
            return super().step_many(s1, s2, pairs)

    bot = SearchBot(engine=Recording(seed=0))
    bot.warm_up()
    assert len(sizes) == 2 + 7 and min(sizes[2:]) >= 6 * 4  # calibration, then a move and 5 switches against 4 replies
    assert bot._pair_seconds > 0 and bot._calibrated
    SearchBot(engine=DeterministicEngine(seed=1)).warm_up()  # the fast sim has nothing to warm up


def test_a_slow_engine_is_still_skipped_after_re_timing():
    me = mon("Pikachu", ("electric",), moves=[move("thunderbolt", "electric"), move("tackle", "normal", 40, "physical")])
    opp = mon("Squirtle", ("water",), moves=[move("surf", "water")])
    slow = ShowdownLikeEngine(seed=0)
    slow.pair_seconds = 0.05  # 10 pairs a round: 500 ms
    bot = SearchBot(engine=slow, budget_ms=100.0)
    bot._pair_seconds = 0.05
    for _ in range(2 * RETIME_EVERY):
        t0 = time.perf_counter()
        bot.choose_action(battle(me, opp))
        assert time.perf_counter() - t0 < 0.4  # a re-timing probe is 4 pairs, never the full round
    assert bot.fallbacks == {"too_slow": 2 * RETIME_EVERY}


def test_default_engine_starts_on_the_first_decision():
    assert SearchBot()._engine is None


def test_opponent_without_revealed_attacks_is_not_harmless():
    bot = SearchBot(engine=DeterministicEngine(seed=42))
    # Even HP and stats, it's faster than us, and we've seen none of its moves
    me = mon("Bulbasaur", ("grass",), moves=[move("gigadrain", "grass")])
    opp = mon("Charmander", ("fire",), spe=150)
    assert bot._matchup(me, opp) == -1.0
    assert not opp.moves  # the guess doesn't touch the opponent's view


def test_fully_revealed_opponent_gets_no_guesses():
    opp = mon("Charmander", ("fire",), moves=[move(f"m{k}", "normal", power=0) for k in range(4)])
    assert SearchBot._with_guessed_moves(opp) is opp


def _moves(name, type, power, category="special", n=4):
    """Four revealed moves, so the opponent view has no guessed attacks to reply with."""
    return [move(f"{name}{k}", type, power, category) for k in range(n)]


def _tera_position(me, opp):
    me.tera_type = me.tera_type or "fire"
    return BattleState("b-tera", 1, me, [me], opp, [opp], BattleField(), can_terastallize=True)


def test_tera_costs_more_on_the_opening_turns_and_is_not_inside_the_score():
    assert tera_cost(1) == tera_cost(2) == TERA_COST_EARLY
    assert tera_cost(3) == tera_cost(8) == TERA_COST_LATER
    assert TERA_COST_EARLY > TERA_COST_LATER
    bot = SearchBot(engine=DeterministicEngine(seed=42))
    opp = mon("Mon2", ("normal",), hp=0)
    me, spent_mon = mon("Mon1", ("normal",)), mon("Mon1", ("normal",))
    spent_mon.terastallized = True
    opp_view = battle(opp, mon("Mon1", ("normal",)))
    held = BattleState("b1", 1, me, [me], opp, [opp], BattleField(), can_terastallize=True)
    spent = BattleState("b1", 1, spent_mon, [spent_mon], opp, [opp], BattleField(), can_terastallize=True)
    # The cost is charged when the action is chosen, so two equal positions score the same
    assert bot.evaluate_state(held, opp_view) == bot.evaluate_state(spent, opp_view)


def test_tera_is_saved_when_it_only_adds_damage():
    # New STAB raises damage but we already win the race, and it neither KOs nor saves us.
    me = mon("Snorlax", ("normal",), hp=400, spe=150, moves=_moves("fireblast", "fire", 110))
    me.stats["spa"] = 200
    me.tera_type = "fire"
    opp = mon("Blissey", ("normal",), hp=500, spe=40, moves=_moves("psychic", "psychic", 60))
    opp.stats["spa"] = 80
    action = SearchBot(engine=DeterministicEngine(seed=42)).choose_action(_tera_position(me, opp))
    assert action.choice.startswith("fireblast") and not action.terastallize


def test_tera_is_used_to_secure_a_ko():
    # The plain hit leaves the target standing; Terastallizing into STAB KOs on every roll.
    me = mon("Snorlax", ("normal",), hp=400, spe=200, moves=_moves("dragonpulse", "dragon", 85))
    me.stats["spa"] = 200
    me.tera_type = "dragon"
    opp = mon("Blissey", ("normal",), hp=140, spe=30, moves=_moves("psychic", "psychic", 40))
    opp.max_hp = 200
    opp.stats["spa"] = 50
    action = SearchBot(engine=DeterministicEngine(seed=42)).choose_action(_tera_position(me, opp))
    assert action.terastallize and action.choice.startswith("dragonpulse")


def test_tera_is_used_to_survive_a_ko():
    # We move first, so Terastallizing into a resist happens before the hit that would KO us.
    me = mon("Arcanine", ("fire",), hp=280, spe=250, moves=_moves("flamethrower", "fire", 90))
    me.stats["spa"] = 180
    me.tera_type = "water"
    opp = mon("Swampert", ("water",), hp=340, spe=60, moves=_moves("hydropump", "water", 110))
    opp.stats["spa"] = 300
    action = SearchBot(engine=DeterministicEngine(seed=42)).choose_action(_tera_position(me, opp))
    assert action.terastallize


def test_tera_is_used_when_it_flips_the_ko_race():
    # Plain is a 3HKO against a 2HKO; Terastallizing into STAB makes it a 2HKO and we are faster.
    me = mon("Snorlax", ("normal",), hp=220, spe=180, moves=_moves("dragonpulse", "dragon", 85))
    me.stats["spa"] = 140
    me.tera_type = "dragon"
    opp = mon("Alakazam", ("psychic",), hp=250, spe=60, moves=_moves("psychic", "psychic", 90))
    opp.stats["spa"] = 200
    bot = SearchBot(engine=DeterministicEngine(seed=42))
    tera_me = mon("Snorlax", ("normal",), hp=220, spe=180, moves=me.moves)
    tera_me.stats["spa"] = 140
    tera_me.terastallized, tera_me.tera_type = True, "dragon"
    assert bot._matchup(me, opp) < bot._matchup(tera_me, opp)
    assert bot.choose_action(_tera_position(me, opp)).terastallize


def test_owned_engine_is_recycled_after_a_long_series(monkeypatch):
    from agents.v1_search import agent as agent_mod

    monkeypatch.setattr(agent_mod, "ENGINE_RECYCLE_BATTLES", 2)
    closed = []

    class Engine:
        def close(self):
            closed.append(1)

        def step_many(self, s1, s2, pairs):
            return []

    monkeypatch.setattr(agent_mod, "default_engine", Engine)
    bot = SearchBot(engine=Engine())
    bot._owns_engine = True
    bot.reset("b1")
    assert closed == []
    bot.reset("b2")
    assert closed == [1]
    assert bot._calibrated  # the replacement was warmed up, not left cold


def test_showdown_like_engine_is_calibrated_once_on_reset():
    class Engine:
        calls = 0

        def step_many(self, s1, s2, pairs):
            Engine.calls += 1
            time.sleep(0.004)
            return []

    bot = SearchBot(engine=Engine())
    bot.reset("b1")
    bot.reset("b2")
    assert Engine.calls == 2  # one discarded cold round, one measured round
    assert bot._pair_seconds > 0


def test_a_fitting_round_is_sent_in_small_calls():
    sizes = []

    class Chunked(ShowdownLikeEngine):
        def step_many(self, s1, s2, pairs, **kwargs):
            sizes.append(len(pairs))
            return super().step_many(s1, s2, pairs)

    me = mon("Pikachu", ("electric",), moves=[move(f"m{k}", "electric") for k in range(4)])
    opp = mon("Squirtle", ("water",), moves=[move("surf", "water")])
    bot = SearchBot(engine=Chunked(seed=0), budget_ms=250, max_samples=1)
    bot._pair_seconds = 0.001
    assert bot.choose_action(battle(me, opp)).choice in {f"m{k}" for k in range(4)}
    assert sizes == [4 * 4]  # one call covers every action against every reply


def test_a_round_that_does_not_fit_uses_the_fast_sim():
    """A full action×reply matrix the estimate puts past the clock is not started."""
    sizes = []

    class Chunked(ShowdownLikeEngine):
        def step_many(self, s1, s2, pairs, **kwargs):
            sizes.append(len(pairs))
            return super().step_many(s1, s2, pairs)

    Chunked.pair_seconds = 0.02  # 16 pairs would be 320 ms, past what the estimate allows
    me = mon("Pikachu", ("electric",), moves=[move(f"m{k}", "electric") for k in range(4)])
    opp = mon("Squirtle", ("water",), moves=[move("surf", "water")])
    bot = SearchBot(engine=Chunked(seed=0), budget_ms=250)
    bot._pair_seconds = 0.02  # 16 pairs project past the round cap
    t0 = time.perf_counter()
    action = bot.choose_action(battle(me, opp))
    assert time.perf_counter() - t0 < 0.2
    assert sizes == []  # fast sim scores every action; a partial Showdown sample is not used
    assert action in battle(me, opp).get_legal_actions()


def test_an_action_that_cannot_fit_uses_the_fast_sim_immediately():
    class Slow(ShowdownLikeEngine):
        def step_many(self, *args, **kwargs):
            raise AssertionError("the slow call should not have been started")

    me = mon("Pikachu", ("electric",), moves=[move("thunderbolt", "electric"), move("tackle", "normal", 40, "physical")])
    opp = mon("Squirtle", ("water",), moves=[move("surf", "water")])
    bot = SearchBot(engine=Slow(seed=0), budget_ms=100)
    bot._pair_seconds = 0.2  # the round projects past the cap, so it is not started
    t0 = time.perf_counter()
    assert bot.choose_action(battle(me, opp)).choice == "thunderbolt"
    assert time.perf_counter() - t0 < 0.15


def test_lookahead_simulator_is_logged(caplog):
    bot = SearchBot(engine=DeterministicEngine(seed=1))
    with caplog.at_level(logging.INFO, logger="agents.v1_search.agent"):
        assert type(bot.engine).__name__ == "DeterministicEngine"
    assert "lookahead simulator: DeterministicEngine" in caplog.text


def _no_op_position(bench_species, bench_types):
    status = lambda id: MoveInfo(id=id, name=id, type="normal", base_power=0, accuracy=1.0, category="status")
    snorlax = mon("Snorlax", ("normal",), spe=30, moves=[move("bodyslam", "normal", 85, "physical"), status("curse"), status("rest"), status("sleeptalk")])
    ghost = mon("Gengar", ("ghost",), moves=[move("shadowball", "ghost", 80)])
    return battle(snorlax, ghost, bench=[mon(bench_species, bench_types, moves=[move("tackle", "normal", 40, "physical")])])


def test_when_every_move_is_a_no_op_a_close_switch_wins():
    # Body Slam cannot hit a Ghost and the other three moves do nothing: the first listed move used to win the tie
    state = _no_op_position("Umbreon", ("dark",))
    assert SearchBot(engine=DeterministicEngine(seed=1)).choose_action(state).choice == "umbreon"


def test_a_no_op_switch_must_still_be_close():
    state = _no_op_position("Machamp", ("fighting",))  # takes a full Shadow Ball: well below passing the turn
    assert SearchBot(engine=DeterministicEngine(seed=1)).choose_action(state).choice == "bodyslam"


def test_the_no_op_rule_only_applies_when_every_move_ties():
    move_a, move_b, switch = Action.create_move("a"), Action.create_move("b"), Action.create_switch("c")
    tied = {move_a: 2.0, move_b: 2.0, switch: 2.0 - NOOP_SWITCH_MARGIN / 2}
    assert SearchBot._pick(tied, 5) == switch
    assert SearchBot._pick({**tied, move_b: 2.1}, 5) == move_b
    assert SearchBot._pick({**tied, switch: 2.0 - 2 * NOOP_SWITCH_MARGIN}, 5) == move_a
    assert SearchBot._pick({move_a: 2.0, switch: 1.9}, 5) == move_a  # a single move is no tie


_BOT = SearchBot(engine=DeterministicEngine(seed=42))


def _sweeper_position(stage, team=5):
    me = mon("Mon1", ("normal",), moves=[move("hit", "normal", 60, "physical")])
    bench = [mon(f"B{k}", ("normal",), moves=[move("hit", "normal", 60, "physical")]) for k in range(team - 1)]
    opp = mon("Sweeper", ("normal",), moves=[move("swordsdance", "normal", 0, "status"), move("hit", "normal", 70, "physical")])
    opp.stats["atk"] = 150
    opp.boosts["atk"] = stage
    return me, bench, opp


def test_sweep_threat_counts_pokemon_a_raised_attack_newly_knocks_out():
    me, bench, opp = _sweeper_position(2)
    team = [me, *bench]
    plain = _BOT._sweep_value(_sweeper_position(0)[2], team)
    assert plain == 0.0
    threat = _BOT._sweep_value(opp, team)
    assert threat > 0
    opp.current_hp = 100
    assert _BOT._sweep_value(opp, team) == threat / 2  # scaled by the sweeper's HP
    opp.current_hp = 0
    assert _BOT._sweep_value(opp, team) == 0.0


def test_sweep_threat_ignores_pokemon_it_already_knocked_out_or_cannot_reach():
    me, bench, opp = _sweeper_position(2)
    for p in (me, *bench):
        p.stats["def"] = 10_000  # unboosted and boosted hits both fail to KO in two
    assert _BOT._sweep_value(opp, [me, *bench]) == 0.0
    fainted = mon("Gone", ("normal",), hp=0)
    me2, bench2, opp2 = _sweeper_position(2, team=1)
    assert _BOT._sweep_value(opp2, [fainted]) == 0.0


def test_evaluation_prices_an_opponent_sweeper_by_its_threat_to_the_team():
    me, bench, opp = _sweeper_position(0)
    base = _score(me, opp, bench)
    me2, bench2, opp2 = _sweeper_position(2)
    boosted = _score(me2, opp2, bench2)
    assert base - boosted > 5 * SearchBot._boost_value(opp2)  # far more than the flat boost term
    me3, bench3, opp3 = _sweeper_position(2, team=1)
    lone = _score(me3, opp3, bench3) - _score(*[_sweeper_position(0, team=1)[i] for i in (0, 2)], _sweeper_position(0, team=1)[1])
    assert base - boosted > abs(lone)  # more of our Pokémon in reach, more it is worth
    # Reversed, our own boosted attacker is worth about as much to us
    mine = _score(opp2, me2, [], bench2)
    assert mine > _score(opp, me, [], bench)


def test_evaluation_prefers_the_sweeper_gone_or_its_boosts_cleared():
    me, bench, opp = _sweeper_position(2)
    boosted = _score(me, opp, bench)
    opp.boosts["atk"] = 0  # Haze, Clear Smog or a phazing move
    assert _score(me, opp, bench) > boosted + 1.0


def test_a_zero_sweep_value_gives_the_old_evaluation():
    me, bench, opp = _sweeper_position(2)
    old = SearchBot(engine=DeterministicEngine(seed=42), sweep_value=0.0)
    mine = BattleState("b1", 1, me, [me, *bench], opp, [opp], BattleField())
    theirs = BattleState("b1", 1, opp, [opp], me, [me, *bench], BattleField())
    assert old.evaluation_components(mine, theirs)["boosts"] == -SearchBot._boost_value(opp)
    assert _BOT.evaluate_state(mine, theirs) < old.evaluate_state(mine, theirs)
