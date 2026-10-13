import random
import time
from agents.random.agent import RandomBot
from agents.v1_search.agent import SearchBot
from arena.runner import load_agent_from_path, run_tournament
from pkmn_engine.action import Action
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState


def test_search_bot_keyword_load():
    bot = load_agent_from_path("v1-search")
    assert isinstance(bot, SearchBot)


def test_search_bot_evaluation_function():
    bot = SearchBot()
    p1 = PokemonState(species="Mon1", types=("normal",), current_hp=100, max_hp=100)
    p2 = PokemonState(species="Mon2", types=("normal",), current_hp=50, max_hp=100)

    s1 = BattleState("b1", 1, p1, [p1], p2, [p2], BattleField())
    s2 = BattleState("b1", 1, p2, [p2], p1, [p1], BattleField())

    score = bot.evaluate_state(s1, s2)
    # P1 has full HP, P2 has 50% HP -> positive score for P1
    assert score > 0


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

    assert elapsed_ms < 100.0  # Search is fast
    assert action.choice == "shadowball"  # Picks decisive winning move


def test_search_bot_vs_random_bot():
    searcher = SearchBot()
    random_bot = RandomBot()

    random.seed(0)  # RandomBot draws from the global RNG
    stats = run_tournament(searcher, random_bot, matches=10, seed=0)
    assert stats.total_matches == 10
    assert stats.challenger_wins > stats.benchmark_wins
    assert stats.challenger_timeouts == 0
