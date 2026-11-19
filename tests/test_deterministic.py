import copy

from pkmn_engine.action import Action
from pkmn_engine.deterministic import DeterministicEngine, apply_residual, switch_out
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

    assert res_a.state1.active_pokemon.current_hp == res_b.state1.active_pokemon.current_hp
    assert res_a.state2.active_pokemon.current_hp == res_b.state2.active_pokemon.current_hp


def test_input_states_not_mutated():
    p1 = create_combatant("Mon1", speed=150)
    p2 = create_combatant("Mon2", speed=100)
    s1, s2 = build_test_state(p1, p2)

    orig_hp1 = s1.active_pokemon.current_hp
    orig_hp2 = s2.active_pokemon.current_hp

    eng = DeterministicEngine(seed=123)
    eng.step(s1, s2, Action.create_move("flamethrower"), Action.create_move("flamethrower"))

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
    assert res.state1.active_pokemon.current_hp == 100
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
    assert res.state1.active_pokemon.current_hp < 200
    assert res.state1.team[0].current_hp == 200


QUICK_ATTACK = MoveInfo(id="quickattack", name="Quick Attack", type="normal", base_power=40, accuracy=1.0, category="physical", priority=1)
THUNDER_WAVE = MoveInfo(id="thunderwave", name="Thunder Wave", type="electric", base_power=0, accuracy=1.0, category="status", status="par")


def test_priority_move_goes_before_faster_mon():
    slow = create_combatant("SlowMon", speed=50)
    slow.moves.append(QUICK_ATTACK)
    fast = create_combatant("FastMon", speed=300, hp=1)
    s1, s2 = build_test_state(slow, fast)

    res = DeterministicEngine(seed=0).step(s1, s2, Action.create_move("quickattack"), Action.create_move("flamethrower"))
    assert res.state2.active_pokemon.is_fainted
    assert res.state1.active_pokemon.current_hp == 200  # FastMon never got to move


def test_paralysis_halves_speed_for_turn_order():
    eng = DeterministicEngine(seed=0)
    fast, slow = create_combatant("Fast", speed=300), create_combatant("Slow", speed=200)
    assert eng.p1_moves_first(fast, slow)
    fast.status = "par"
    assert not eng.p1_moves_first(fast, slow)
    assert eng.p1_moves_first(fast, slow, priority1=1)


def test_full_paralysis_about_a_quarter_of_the_time():
    eng = DeterministicEngine(seed=0)
    mon = create_combatant("Par", speed=100)
    mon.status = "par"
    stuck = sum(not eng.can_move(mon) for _ in range(4000)) / 4000
    assert 0.22 < stuck < 0.28


def test_sleep_lasts_one_to_three_turns():
    eng = DeterministicEngine(seed=0)
    counts = {1: 0, 2: 0, 3: 0}
    for _ in range(3000):
        mon = create_combatant("Sleepy", speed=100)
        mon.status, turns = "slp", 0
        while not eng.can_move(mon):
            turns += 1
        assert mon.status is None  # wakes and moves on the same turn
        counts[turns] += 1
    assert all(900 < c < 1100 for c in counts.values())  # uniform over 1-3 turns asleep


def test_burn_and_poison_residual_damage():
    for status, lost in (("brn", 200 // 16), ("psn", 200 // 8)):
        p1, p2 = create_combatant("A", speed=100), create_combatant("B", speed=50)
        p1.status = status
        p1.moves = p2.moves = [THUNDER_WAVE]  # moves deal no damage
        s1, s2 = build_test_state(p1, p2)
        res = DeterministicEngine(seed=0).step(s1, s2, Action.create_move("thunderwave"), Action.create_move("thunderwave"))
        assert res.state1.active_pokemon.current_hp == 200 - lost


def test_toxic_damage_escalates_and_resets_on_switch():
    mon = create_combatant("Tox", speed=100, hp=160)
    mon.status = "tox"
    assert [apply_residual(mon) for _ in range(3)] == [10, 20, 30]
    switch_out(mon)
    assert apply_residual(mon) == 10


def test_status_moves_inflict_status_unless_immune():
    eng = DeterministicEngine(seed=0)
    attacker, target = create_combatant("A", speed=100), create_combatant("B", speed=100)
    eng.attack(attacker, target, THUNDER_WAVE, None)
    assert target.status == "par" and target.current_hp == 200

    target.types = ("ground",)  # Thunder Wave doesn't affect Ground types
    target.status = None
    eng.attack(attacker, target, THUNDER_WAVE, None)
    assert target.status is None

    target.types = ("fire",)  # Fire types can't be burned
    will_o_wisp = MoveInfo(id="willowisp", name="Will-O-Wisp", type="fire", base_power=0, accuracy=1.0, category="status", status="brn")
    eng.attack(attacker, target, will_o_wisp, None)
    assert target.status is None

    target.status = "slp"  # one major status at a time
    eng.attack(attacker, target, THUNDER_WAVE, None)
    assert target.status == "slp"


def test_secondary_status_chance():
    eng = DeterministicEngine(seed=0)
    scald = MoveInfo(id="scald", name="Scald", type="water", base_power=80, accuracy=1.0, category="special", status="brn", status_chance=0.3)
    burned = 0
    for _ in range(2000):
        target = create_combatant("T", speed=100, hp=10000)
        target.types = ("normal",)
        eng.attack(create_combatant("A", speed=100), target, scald, None)
        burned += target.status == "brn"
    assert 0.27 < burned / 2000 < 0.33


def test_ko_of_the_last_revealed_opponent_ends_the_battle_only_when_its_team_is_complete():
    attacker, defender = create_combatant("Charizard", speed=120), create_combatant("Arcanine", speed=80, hp=1)
    for team_size, winner in ((None, "p1"), (1, "p1"), (6, None)):
        s1, s2 = build_test_state(copy.deepcopy(attacker), copy.deepcopy(defender))
        s1.opponent_team_size = team_size
        r = DeterministicEngine(seed=1).step(s1, s2, Action.create_move("flamethrower"), Action.create_move("flamethrower"))
        assert r.state2.active_pokemon.is_fainted
        assert r.winner == winner
