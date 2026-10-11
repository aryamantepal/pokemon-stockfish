import time
from agents.random.agent import RandomBot
from agents.v0_heuristic.agent import HeuristicBot
from pkmn_engine.action import ActionType
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState


def test_random_bot_selects_legal_action():
    bot = RandomBot()
    mon = PokemonState(
        species="Pikachu",
        types=("electric",),
        current_hp=100,
        max_hp=100,
        moves=[MoveInfo(id="thunderbolt", name="Thunderbolt", type="electric", base_power=90, accuracy=1.0, category="special")],
    )
    opp = PokemonState(species="Squirtle", types=("water",), current_hp=100, max_hp=100)

    state = BattleState(
        battle_id="b1",
        turn_number=1,
        active_pokemon=mon,
        team=[mon],
        opponent_active=opp,
        opponent_revealed_team=[opp],
        field=BattleField(),
    )

    action = bot.choose_action(state)
    assert action in state.get_legal_actions()


def test_heuristic_bot_selects_ko_move():
    bot = HeuristicBot()
    attacker = PokemonState(
        species="Gengar",
        types=("ghost", "poison"),
        current_hp=200,
        max_hp=200,
        stats={"hp": 200, "atk": 150, "def": 150, "spa": 350, "spd": 150, "spe": 300},
        moves=[
            MoveInfo(id="shadowball", name="Shadow Ball", type="ghost", base_power=80, accuracy=1.0, category="special"),
            MoveInfo(id="tackle", name="Tackle", type="normal", base_power=40, accuracy=1.0, category="physical"),
        ],
    )
    defender = PokemonState(
        species="Alakazam",
        types=("psychic",),
        current_hp=45,  # Within KO range for Shadow Ball
        max_hp=200,
        stats={"hp": 200, "atk": 100, "def": 100, "spa": 300, "spd": 200, "spe": 250},
    )

    state = BattleState(
        battle_id="b2",
        turn_number=1,
        active_pokemon=attacker,
        team=[attacker],
        opponent_active=defender,
        opponent_revealed_team=[defender],
        field=BattleField(),
    )

    t0 = time.perf_counter()
    action = bot.choose_action(state)
    latency_ms = (time.perf_counter() - t0) * 1000.0

    # Decision should be fast (< 50ms)
    assert latency_ms < 50.0
    # Should choose Shadow Ball for the KO
    assert action.choice == "shadowball"


def test_heuristic_bot_switches_on_heavy_disadvantage():
    bot = HeuristicBot()
    # Scizor facing Charizard (4x Fire weakness, Charizard outspeeds)
    active = PokemonState(
        species="Scizor",
        types=("bug", "steel"),
        current_hp=100,
        max_hp=280,
        stats={"hp": 280, "atk": 300, "def": 250, "spa": 100, "spd": 200, "spe": 150},
        moves=[MoveInfo(id="bulletpunch", name="Bullet Punch", type="steel", base_power=40, accuracy=1.0, category="physical")],
    )
    # Bench mon resists Fire and has high HP
    bench = PokemonState(
        species="Tyranitar",
        types=("rock", "dark"),
        current_hp=340,
        max_hp=340,
        stats={"hp": 340, "atk": 350, "def": 280, "spa": 200, "spd": 300, "spe": 180},
        moves=[MoveInfo(id="stoneedge", name="Stone Edge", type="rock", base_power=100, accuracy=0.8, category="physical")],
    )
    opp = PokemonState(
        species="Charizard",
        types=("fire", "flying"),
        current_hp=260,
        max_hp=260,
        stats={"hp": 260, "atk": 200, "def": 180, "spa": 300, "spd": 190, "spe": 290},
    )

    state = BattleState(
        battle_id="b3",
        turn_number=1,
        active_pokemon=active,
        team=[active, bench],
        opponent_active=opp,
        opponent_revealed_team=[opp],
        field=BattleField(),
    )

    action = bot.choose_action(state)
    # Bot should tactically switch into Tyranitar
    assert action.is_switch is True
    assert action.choice == "tyranitar"
