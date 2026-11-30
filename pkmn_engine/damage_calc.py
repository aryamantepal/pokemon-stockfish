"""The damage and speed formulas shared by the fast sim, its lookahead engine and the bots."""

from __future__ import annotations

import random
from typing import Optional

from pkmn_engine.data.type_chart import get_type_multiplier
from pkmn_engine.state import MoveInfo, PokemonState

MIN_ROLL = 0.85
AVG_ROLL = 0.925  # mean of the uniform 0.85-1.00 damage roll
CRIT_CHANCE = 1 / 24  # Gen 7+ base crit rate
CRIT_MULT = 1.5
_SUN_MULT = {"fire": 1.5, "water": 0.5}
_RAIN_MULT = {"water": 1.5, "fire": 0.5}


def calculate_stat_with_boost(base_stat: int, boost: int) -> float:
    """Calculate effective in-battle stat accounting for stat stages (-6 to +6)."""
    b = max(-6, min(6, boost))
    if b >= 0:
        multiplier = (2.0 + b) / 2.0
    else:
        multiplier = 2.0 / (2.0 - b)
    return base_stat * multiplier


def effective_speed(pokemon: PokemonState) -> float:
    """Speed after stat stages and paralysis."""
    speed = calculate_stat_with_boost(pokemon.stats.get("spe", 100), pokemon.boosts.get("spe", 0))
    return speed * 0.5 if pokemon.status == "par" else speed


def calculate_damage(
    attacker: PokemonState,
    defender: PokemonState,
    move: MoveInfo,
    weather: Optional[str] = None,
    rng: Optional[random.Random] = None,
    crit: bool = False,
) -> float:
    """HP one hit of ``move`` takes off ``defender`` if it lands (Showdown's formula, simplified).

    Without ``rng`` this is the expected damage (average roll). With ``rng`` the roll is
    drawn from it, as the fast sim does. Status moves and immunities deal 0 and draw no
    roll; any other hit deals at least 1. Accuracy is not applied, and the hit is a
    crit only if ``crit`` is set (the caller rolls for it).
    """
    if move.category == "status" or move.base_power <= 0:
        return 0.0

    if move.category == "physical":
        atk, defense = "atk", "def"
    else:
        atk, defense = "spa", "spd"
    atk_boost, def_boost = attacker.boosts.get(atk, 0), defender.boosts.get(defense, 0)
    if crit:  # a crit ignores the attacker's drops and the defender's boosts
        atk_boost, def_boost = max(0, atk_boost), min(0, def_boost)
    effective_atk = calculate_stat_with_boost(attacker.stats.get(atk, 100), atk_boost)
    effective_def = max(1.0, calculate_stat_with_boost(defender.stats.get(defense, 100), def_boost))

    level = attacker.level
    base = ((((2 * level / 5) + 2) * move.base_power * effective_atk / effective_def) / 50) + 2

    move_type = move.type.lower()
    stab = 1.5 if move_type in attacker.effective_types else 1.0

    type_mult = get_type_multiplier(move_type, defender.effective_types)
    if type_mult == 0.0:
        return 0.0

    burn_mult = 0.5 if (attacker.status == "brn" and move.category == "physical") else 1.0

    weather_mult = 1.0
    if weather:
        w = weather.lower()
        if "sun" in w:
            weather_mult = _SUN_MULT.get(move_type, 1.0)
        elif "rain" in w:
            weather_mult = _RAIN_MULT.get(move_type, 1.0)

    roll = rng.uniform(MIN_ROLL, 1.00) if rng is not None else AVG_ROLL
    crit_mult = CRIT_MULT if crit else 1.0
    return max(1.0, base * stab * type_mult * burn_mult * weather_mult * crit_mult * roll)
