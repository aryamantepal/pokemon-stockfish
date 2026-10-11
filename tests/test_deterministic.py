from pkmn_engine.action import Action
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState


def create_combatant(name: str, speed: int, hp: int = 200, move_accuracy: float = 1.0) -> PokemonState:
    return PokemonState(
        species=name,
        types=("fire",),
        current_hp=hp,
        max_hp=hp,
        stats={"hp": hp, "atk": 150, "def": 100, "spa": 150, "spd": 100, "spe": speed},
        moves=[
            MoveInfo(id="flamethrower", name="Flamethrower", type="fire", base_power=90, accuracy=move_accuracy, category="special"),
            MoveInfo(id="fireblast", name="Fire Blast", type="fire", base_power=110, accuracy=0.85, category="special"),
        ],
        tera_type="fire",
    )


def build_test_state(p1: PokemonState, p2: PokemonState) -> tuple[BattleState, BattleState]:
    s1 = BattleState(
        battle_id="test",
        turn_number=1,
        active_pokemon=p1,
        team=[p1],
        opponent_active=p2,
        opponent_revealed_team=[p2],
        field=BattleField(),
    )
    s2 = BattleState(
        battle_id="test",
        turn_number=1,
        active_pokemon=p2,
        team=[p2],
        opponent_active=p1,
        opponent_revealed_team=[p1],
        field=BattleField(),
    )
    return s1, s2


def test_seed_exact_reproducibility():
    p1_a = create_combatant("FastMon", speed=200)
    p2_a = create_combatant("SlowMon", speed=100)
    s1_a, s2_a = build_test_state(p1_a, p2_a)

    p1_b = create_combatant("FastMon", speed=200)
    p2_b = create_combatant("SlowMon", speed=100)
    s1_b, s2_b = build_test_state(p1_b, p2_b)

    eng_a = DeterministicEngine(seed=42)
    eng_b = DeterministicEngine(seed=42)

    act1 = Action.create_move("fireblast")  # 85% accuracy
    act2 = Action.create_move("flamethrower")

    res_a = eng_a.step(s1_a, s2_a, act1, act2)
    res_b = eng_b.step(s1_b, s2_b, act1, act2)

    # Identical HP results
    assert res_a.state1.active_pokemon.current_hp == res_b.state1.active_pokemon.current_hp
    assert res_a.state2.active_pokemon.current_hp == res_b.state2.active_pokemon.current_hp
    # Identical event logs
    assert res_a.events == res_b.events


def test_input_states_not_mutated():
    p1 = create_combatant("Mon1", speed=150)
    p2 = create_combatant("Mon2", speed=100)
    s1, s2 = build_test_state(p1, p2)

    orig_hp1 = s1.active_pokemon.current_hp
    orig_hp2 = s2.active_pokemon.current_hp

    eng = DeterministicEngine(seed=123)
    eng.step(s1, s2, Action.create_move("flamethrower"), Action.create_move("flamethrower"))

    # Original states remain completely untouched
    assert s1.active_pokemon.current_hp == orig_hp1
    assert s2.active_pokemon.current_hp == orig_hp2


def test_speed_priority():
    p1 = create_combatant("FastMon", speed=300, hp=100)
    p2 = create_combatant("FragileSlowMon", speed=50, hp=40)  # Will faint in 1 hit
    s1, s2 = build_test_state(p1, p2)

    eng = DeterministicEngine(seed=99)
    res = eng.step(s1, s2, Action.create_move("flamethrower"), Action.create_move("flamethrower"))

    # FastMon attacked first, knocked out FragileSlowMon before it could attack
    assert res.state2.active_pokemon.is_fainted is True
    assert res.state1.active_pokemon.current_hp == 100  # Took no damage
    assert res.is_game_over is True
    assert res.winner == "p1"


def test_switch_priority_over_moves():
    active = create_combatant("ActiveMon", speed=100)
    bench = create_combatant("BenchMon", speed=120)
    opp = create_combatant("OppMon", speed=200)

    s1 = BattleState(
        battle_id="test",
        turn_number=1,
        active_pokemon=active,
        team=[active, bench],
        opponent_active=opp,
        opponent_revealed_team=[opp],
        field=BattleField(),
    )
    s2 = BattleState(
        battle_id="test",
        turn_number=1,
        active_pokemon=opp,
        team=[opp],
        opponent_active=active,
        opponent_revealed_team=[active],
        field=BattleField(),
    )

    eng = DeterministicEngine(seed=1)
    res = eng.step(s1, s2, Action.create_switch("benchmon"), Action.create_move("flamethrower"))

    # Switch happened before OppMon attack: BenchMon took the hit
    assert res.state1.active_pokemon.species == "BenchMon"
    assert "P1 switched to BenchMon" in res.events[0]
