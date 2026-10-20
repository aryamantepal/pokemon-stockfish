import random
import time
from agents.random.agent import RandomBot
from agents.v1_search.agent import SearchBot
from arena.runner import run_tournament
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
    bot = SearchBot()
    p1 = PokemonState(species="Mon1", types=("normal",), current_hp=100, max_hp=100)
    p2 = PokemonState(species="Mon2", types=("normal",), current_hp=50, max_hp=100)

    s1 = BattleState("b1", 1, p1, [p1], p2, [p2], BattleField())
    s2 = BattleState("b1", 1, p2, [p2], p1, [p1], BattleField())

    score = bot.evaluate_state(s1, s2)
    # P1 has full HP, P2 has 50% HP -> positive score for P1
    assert score > 0


def test_evaluation_counts_status():
    bot = SearchBot()
    me, opp = mon("Mon1", ("normal",)), mon("Mon2", ("normal",))
    healthy = bot.evaluate_state(battle(me, opp), battle(opp, me))
    me.status = "tox"
    assert bot.evaluate_state(battle(me, opp), battle(opp, me)) < healthy


def test_search_bot_chooses_lethal_move():
    bot = SearchBot()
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
    assert SearchBot().choose_action(state).choice == "bulbasaur"


def test_forced_switch_when_both_actives_fainted():
    fainted, bench = mon("Pikachu", ("electric",), hp=0), mon("Bulbasaur", ("grass",), moves=[move("gigadrain", "grass")])
    opp = mon("Squirtle", ("water",), hp=0, moves=[move("surf", "water")])
    state = BattleState("b1", 3, fainted, [fainted, bench], opp, [opp], BattleField(), force_switch=True)
    assert SearchBot().choose_action(state).choice == "bulbasaur"


def test_unrevealed_opponent_moves_are_guessed_from_its_types():
    opp = mon("Charmander", ("fire",))
    guessed = SearchBot._with_guessed_moves(opp)
    assert [m.type for m in guessed.moves] == ["fire"] and not opp.moves


def test_opponent_view_without_a_revealed_team():
    opp = mon("Charmander", ("fire",))
    state = BattleState("b1", 1, mon("Bulbasaur", ("grass",)), [], opp, [], BattleField())
    view = SearchBot()._opponent_view(state)
    assert len(view.team) == 1 and view.active_pokemon is view.team[0]


def test_search_bot_vs_random_bot():
    searcher = SearchBot()
    random_bot = RandomBot()

    random.seed(0)  # RandomBot draws from the global RNG
    stats = run_tournament(searcher, random_bot, matches=10, seed=0)
    assert stats.total_matches == 10
    assert stats.challenger_wins > stats.benchmark_wins
    assert stats.challenger_timeouts == 0
