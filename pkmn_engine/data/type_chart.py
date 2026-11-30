"""Gen 9 Type Chart & Effectiveness Utilities."""

from typing import Dict, Tuple

# Type effectiveness dictionary: Attacking Type -> {Defending Type: Multiplier}
TYPE_CHART: Dict[str, Dict[str, float]] = {
    "normal": {
        "rock": 0.5, "ghost": 0.0, "steel": 0.5,
    },
    "fire": {
        "fire": 0.5, "water": 0.5, "grass": 2.0, "ice": 2.0, "bug": 2.0, "rock": 0.5, "dragon": 0.5, "steel": 2.0,
    },
    "water": {
        "fire": 2.0, "water": 0.5, "grass": 0.5, "ground": 2.0, "rock": 2.0, "dragon": 0.5,
    },
    "electric": {
        "water": 2.0, "electric": 0.5, "grass": 0.5, "ground": 0.0, "flying": 2.0, "dragon": 0.5,
    },
    "grass": {
        "fire": 0.5, "water": 2.0, "grass": 0.5, "poison": 0.5, "ground": 2.0, "flying": 0.5, "bug": 0.5, "rock": 2.0, "dragon": 0.5, "steel": 0.5,
    },
    "ice": {
        "fire": 0.5, "water": 0.5, "grass": 2.0, "ice": 0.5, "ground": 2.0, "flying": 2.0, "dragon": 2.0, "steel": 0.5,
    },
    "fighting": {
        "normal": 2.0, "ice": 2.0, "poison": 0.5, "flying": 0.5, "psychic": 0.5, "bug": 0.5, "rock": 2.0, "ghost": 0.0, "dark": 2.0, "steel": 2.0, "fairy": 0.5,
    },
    "poison": {
        "grass": 2.0, "poison": 0.5, "ground": 0.5, "rock": 0.5, "ghost": 0.5, "steel": 0.0, "fairy": 2.0,
    },
    "ground": {
        "fire": 2.0, "electric": 2.0, "grass": 0.5, "poison": 2.0, "flying": 0.0, "bug": 0.5, "rock": 2.0, "steel": 2.0,
    },
    "flying": {
        "electric": 0.5, "grass": 2.0, "fighting": 2.0, "bug": 2.0, "rock": 0.5, "steel": 0.5,
    },
    "psychic": {
        "fighting": 2.0, "poison": 2.0, "psychic": 0.5, "dark": 0.0, "steel": 0.5,
    },
    "bug": {
        "fire": 0.5, "grass": 2.0, "fighting": 0.5, "poison": 0.5, "flying": 0.5, "psychic": 2.0, "ghost": 0.5, "dark": 2.0, "steel": 0.5, "fairy": 0.5,
    },
    "rock": {
        "fire": 2.0, "ice": 2.0, "fighting": 0.5, "ground": 0.5, "flying": 2.0, "bug": 2.0, "steel": 0.5,
    },
    "ghost": {
        "normal": 0.0, "psychic": 2.0, "ghost": 2.0, "dark": 0.5,
    },
    "dragon": {
        "dragon": 2.0, "steel": 0.5, "fairy": 0.0,
    },
    "dark": {
        "fighting": 0.5, "psychic": 2.0, "ghost": 2.0, "dark": 0.5, "fairy": 0.5,
    },
    "steel": {
        "fire": 0.5, "water": 0.5, "electric": 0.5, "ice": 2.0, "rock": 2.0, "steel": 0.5, "fairy": 2.0,
    },
    "fairy": {
        "fire": 0.5, "fighting": 2.0, "poison": 0.5, "dragon": 2.0, "dark": 2.0, "steel": 0.5,
    },
}


_MULTIPLIERS: Dict[Tuple[str, Tuple[str, ...]], float] = {}


def get_type_multiplier(attack_type: str, defending_types: Tuple[str, ...] | list[str]) -> float:
    """Calculate the type effectiveness multiplier of an attack against defending types.

    Multipliers can be 0.0 (immune), 0.25 (double resisted), 0.5 (resisted), 1.0 (neutral),
    2.0 (super effective), or 4.0 (double super effective). Answers are remembered per (attack, defending types).
    """
    key = (attack_type, tuple(defending_types))
    found = _MULTIPLIERS.get(key)
    if found is None:
        found = _MULTIPLIERS[key] = _type_multiplier(attack_type, key[1])
    return found


def _type_multiplier(attack_type: str, defending_types: Tuple[str, ...]) -> float:
    atk = attack_type.strip().lower()
    if atk not in TYPE_CHART:
        return 1.0

    multiplier = 1.0
    for def_type in defending_types:
        if not def_type:
            continue
        dt = def_type.strip().lower()
        multiplier *= TYPE_CHART[atk].get(dt, 1.0)

    return multiplier
