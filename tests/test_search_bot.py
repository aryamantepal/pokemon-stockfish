import random
import time
from agents.random.agent import RandomBot
from agents.v1_search.agent import SearchBot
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


def test_evaluation_uses_the_engines_sampled_opponent_moves():
    # The opponent has revealed nothing: it gets a stand-in Fighting attack, unless the engine sampled its set
    bot = SearchBot(engine=DeterministicEngine(seed=0))
    me = mon("Pikachu", ("electric",), hp=50, spe=50, moves=[move("thunderbolt", "electric", 40)])
    opp = mon("Machamp", ("fighting",), moves=[])
    state = battle(me, opp)
    result = DeterministicEngine(seed=0).step(state, bot._opponent_view(state, guess=False), Action.create_move("thunderbolt"), Action.create_move("struggle"))
    result.state1.active_pokemon.current_hp = result.state2.opponent_active.current_hp = 50
    guessed = bot._evaluate(result)
    result.hidden_moves = ({}, {0: [move("closecombat", "fighting", 120, "physical")]})
    attacker = bot._evaluate(result)
    # A sampled set with no attack replaces the stand-ins rather than adding to them
    result.hidden_moves = ({}, {0: [move("bulkup", "fighting", 0, "status")]})
    support = bot._evaluate(result)
    assert attacker < support and guessed < support
    assert result.state2.active_pokemon.moves == []  # the result itself is left alone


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
