"""Damage calculation approximations for Gen 9 battle evaluations."""

from typing import Optional

from pkmn_engine.data.type_chart import get_type_multiplier
from pkmn_engine.state import MoveInfo, PokemonState


def calculate_stat_with_boost(base_stat: int, boost: int) -> float:
    """Calculate effective in-battle stat accounting for stat stages (-6 to +6)."""
    b = max(-6, min(6, boost))
    if b >= 0:
        multiplier = (2.0 + b) / 2.0
    else:
        multiplier = 2.0 / (2.0 - b)
    return base_stat * multiplier


def calculate_expected_damage(
    attacker: PokemonState,
    defender: PokemonState,
    move: MoveInfo,
    weather: Optional[str] = None,
) -> float:
    """Compute expected damage dealt by move against defender in HP points.

    Uses standard Pokémon Showdown damage formula with average RNG roll (0.925).
    """
    if move.category == "status" or move.base_power <= 0:
        return 0.0

    # Attacking and Defending stats
    if move.category == "physical":
        atk_stat = attacker.stats.get("atk", 100)
        atk_boost = attacker.boosts.get("atk", 0)
        def_stat = defender.stats.get("def", 100)
        def_boost = defender.boosts.get("def", 0)
    else:  # special
        atk_stat = attacker.stats.get("spa", 100)
        atk_boost = attacker.boosts.get("spa", 0)
        def_stat = defender.stats.get("spd", 100)
        def_boost = defender.boosts.get("spd", 0)

    effective_atk = calculate_stat_with_boost(atk_stat, atk_boost)
    effective_def = calculate_stat_with_boost(def_stat, def_boost)
    effective_def = max(1.0, effective_def)

    # Base damage
    level = attacker.level
    base = ((((2 * level / 5) + 2) * move.base_power * effective_atk / effective_def) / 50) + 2

    # STAB (Same Type Attack Bonus)
    move_type = move.type.lower()
    attacker_types = [t.lower() for t in attacker.effective_types]
    if move_type in attacker_types:
        stab = 1.5
    else:
        stab = 1.0

    # Type effectiveness
    type_mult = get_type_multiplier(move_type, defender.effective_types)
    if type_mult == 0.0:
        return 0.0

    # Burn reduction for physical attacks
    burn_mult = 1.0
    if attacker.status == "brn" and move.category == "physical":
        burn_mult = 0.5

    # Weather multiplier
    weather_mult = 1.0
    if weather:
        w = weather.lower()
        if "sun" in w:
            if move_type == "fire":
                weather_mult = 1.5
            elif move_type == "water":
                weather_mult = 0.5
        elif "rain" in w:
            if move_type == "water":
                weather_mult = 1.5
            elif move_type == "fire":
                weather_mult = 0.5

    # Average damage roll (0.925 average across 0.85 - 1.00)
    avg_roll = 0.925
    accuracy = min(1.0, max(0.1, move.accuracy))

    damage = base * stab * type_mult * burn_mult * weather_mult * avg_roll * accuracy
    return max(1.0, damage)


def is_guaranteed_ko(
    attacker: PokemonState,
    defender: PokemonState,
    move: MoveInfo,
    weather: Optional[str] = None,
) -> bool:
    """Check if move is guaranteed to knock out defender even on the lowest damage roll (0.85)."""
    expected = calculate_expected_damage(attacker, defender, move, weather)
    min_damage = expected * (0.85 / 0.925)
    return min_damage >= defender.current_hp
