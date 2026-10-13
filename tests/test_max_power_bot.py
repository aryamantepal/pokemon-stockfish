import random
from agents.max_power.agent import MaxPowerBot
from agents.random.agent import RandomBot
from arena.runner import load_agent_from_path, run_tournament
from pkmn_engine.action import Action
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState


def test_max_power_bot_selects_highest_base_power():
    bot = MaxPowerBot()
    attacker = PokemonState(
        species="Charizard",
        types=("fire", "flying"),
        current_hp=100,
        max_hp=100,
        moves=[
            MoveInfo(id="ember", name="Ember", type="fire", base_power=40, accuracy=1.0, category="special"),
            MoveInfo(id="flamethrower", name="Flamethrower", type="fire", base_power=90, accuracy=1.0, category="special"),
            MoveInfo(id="fireblast", name="Fire Blast", type="fire", base_power=110, accuracy=0.85, category="special"),
            MoveInfo(id="scratch", name="Scratch", type="normal", base_power=40, accuracy=1.0, category="physical"),
        ],
    )
    defender = PokemonState(species="Venusaur", types=("grass",), current_hp=100, max_hp=100)

    state = BattleState(
        battle_id="b-maxpower",
        turn_number=1,
        active_pokemon=attacker,
        team=[attacker],
        opponent_active=defender,
        opponent_revealed_team=[defender],
        field=BattleField(),
    )

    action = bot.choose_action(state)
    assert action.choice == "fireblast"  # 110 BP is highest


def test_max_power_bot_loads_from_keyword():
    bot = load_agent_from_path("max-power")
    assert isinstance(bot, MaxPowerBot)


def test_max_power_bot_vs_random_bot():
    max_power = MaxPowerBot()
    random_bot = RandomBot()

    random.seed(0)  # RandomBot draws from the global RNG
    stats = run_tournament(max_power, random_bot, matches=10, seed=0)
    assert stats.total_matches == 10
    assert stats.challenger_wins > stats.benchmark_wins  # MaxPowerBot should consistently beat RandomBot
