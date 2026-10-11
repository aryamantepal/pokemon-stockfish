from pkmn_engine.damage_calc import (
    calculate_expected_damage,
    calculate_stat_with_boost,
    is_guaranteed_ko,
)
from pkmn_engine.state import MoveInfo, PokemonState


def test_calculate_stat_with_boost():
    base = 100
    assert calculate_stat_with_boost(base, 0) == 100.0
    assert calculate_stat_with_boost(base, 1) == 150.0
    assert calculate_stat_with_boost(base, 2) == 200.0
    assert calculate_stat_with_boost(base, -1) == 100.0 * (2.0 / 3.0)
    assert calculate_stat_with_boost(base, -2) == 50.0


def test_damage_calc_super_effective_stab():
    attacker = PokemonState(
        species="Kyogre",
        types=("water",),
        current_hp=341,
        max_hp=341,
        stats={"hp": 341, "atk": 210, "def": 216, "spa": 399, "spd": 316, "spe": 216},
        moves=[],
    )
    defender = PokemonState(
        species="Groudon",
        types=("ground",),
        current_hp=341,
        max_hp=341,
        stats={"hp": 341, "atk": 399, "def": 316, "spa": 210, "spd": 216, "spe": 216},
        moves=[],
    )
    surf = MoveInfo(
        id="surf",
        name="Surf",
        type="water",
        base_power=90,
        accuracy=1.0,
        category="special",
    )

    damage = calculate_expected_damage(attacker, defender, surf)
    # Kyogre special attack into ground defender is super effective (2x) + STAB (1.5x)
    assert damage > 200.0


def test_guaranteed_ko():
    attacker = PokemonState(
        species="Mewtwo",
        types=("psychic",),
        current_hp=300,
        max_hp=300,
        stats={"hp": 300, "atk": 250, "def": 200, "spa": 400, "spd": 200, "spe": 350},
    )
    defender = PokemonState(
        species="LowHpMon",
        types=("normal",),
        current_hp=20,  # only 20 HP left
        max_hp=200,
        stats={"hp": 200, "atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 100},
    )
    psystrike = MoveInfo(
        id="psystrike",
        name="Psystrike",
        type="psychic",
        base_power=100,
        accuracy=1.0,
        category="special",
    )
    assert is_guaranteed_ko(attacker, defender, psystrike) is True
