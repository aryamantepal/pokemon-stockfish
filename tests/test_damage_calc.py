import random

from pkmn_engine.damage_calc import AVG_ROLL, CRIT_MULT, MIN_ROLL, calculate_damage, calculate_stat_with_boost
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

    damage = calculate_damage(attacker, defender, surf)
    # Kyogre special attack into ground defender is super effective (2x) + STAB (1.5x)
    assert damage > 200.0

    # Rolled mode draws a roll in [0.85, 1.00] from the RNG
    rolled = [calculate_damage(attacker, defender, surf, rng=random.Random(s)) for s in range(20)]
    assert all(damage * MIN_ROLL / AVG_ROLL <= r <= damage / AVG_ROLL for r in rolled)
    assert len(set(rolled)) > 1


def test_status_moves_and_immunities_deal_no_damage():
    mon = PokemonState(species="Gengar", types=("ghost",), current_hp=100, max_hp=100)
    tackle = MoveInfo(id="tackle", name="Tackle", type="normal", base_power=40, accuracy=1.0, category="physical")
    growl = MoveInfo(id="growl", name="Growl", type="normal", base_power=0, accuracy=1.0, category="status")
    rng = random.Random(0)
    assert calculate_damage(mon, mon, tackle, rng=rng) == 0.0
    assert calculate_damage(mon, mon, growl, rng=rng) == 0.0
    assert rng.random() == random.Random(0).random()  # no roll was drawn


def test_crit_multiplies_damage_and_ignores_unfavourable_boosts():
    attacker = PokemonState(species="A", types=("normal",), current_hp=100, max_hp=100, status="brn")
    defender = PokemonState(species="B", types=("water",), current_hp=100, max_hp=100)
    slash = MoveInfo(id="slash", name="Slash", type="normal", base_power=70, accuracy=1.0, category="physical")
    normal = calculate_damage(attacker, defender, slash)
    assert calculate_damage(attacker, defender, slash, crit=True) == normal * CRIT_MULT  # burn still applies

    attacker.boosts["atk"], defender.boosts["def"] = -2, 2
    assert calculate_damage(attacker, defender, slash, crit=True) == normal * CRIT_MULT
    attacker.boosts["atk"] = 2  # the attacker's own boosts still count
    assert calculate_damage(attacker, defender, slash, crit=True) > normal * CRIT_MULT
