"""Daily Red challenge mode: Boss roster and deterministic daily draft generation."""

from __future__ import annotations

import copy
import hashlib
import random
from typing import List, Optional

from pkmn_engine.state import MoveInfo, PokemonState


def get_boss_team(boss_name: str = "red") -> List[PokemonState]:
    """Returns Champion Red's iconic 6-Pokémon endgame boss team."""
    # 1. Pikachu (Lead speedster)
    pikachu = PokemonState(
        species="Red-Pikachu",
        types=("electric",),
        current_hp=211,
        max_hp=211,
        level=88,
        stats={"hp": 211, "atk": 250, "def": 120, "spa": 240, "spd": 140, "spe": 290},
        moves=[
            MoveInfo(id="volttackle", name="Volt Tackle", type="electric", base_power=120, accuracy=1.00, category="physical"),
            MoveInfo(id="irontail", name="Iron Tail", type="steel", base_power=100, accuracy=0.75, category="physical"),
            MoveInfo(id="quickattack", name="Quick Attack", type="normal", base_power=40, accuracy=1.00, category="physical"),
            MoveInfo(id="thunderbolt", name="Thunderbolt", type="electric", base_power=90, accuracy=1.00, category="special"),
        ],
        item="light ball",
        tera_type="electric",
    )

    # 2. Charizard (Special Fire/Flying Sweeper)
    charizard = PokemonState(
        species="Red-Charizard",
        types=("fire", "flying"),
        current_hp=260,
        max_hp=260,
        level=84,
        stats={"hp": 260, "atk": 180, "def": 178, "spa": 280, "spd": 190, "spe": 270},
        moves=[
            MoveInfo(id="flamethrower", name="Flamethrower", type="fire", base_power=90, accuracy=1.00, category="special"),
            MoveInfo(id="airslash", name="Air Slash", type="flying", base_power=75, accuracy=0.95, category="special"),
            MoveInfo(id="solarbeam", name="Solar Beam", type="grass", base_power=120, accuracy=1.00, category="special"),
            MoveInfo(id="focusblast", name="Focus Blast", type="fighting", base_power=120, accuracy=0.70, category="special"),
        ],
        item="charcoal",
        tera_type="fire",
    )

    # 3. Blastoise (Bulky Water Tank)
    blastoise = PokemonState(
        species="Red-Blastoise",
        types=("water",),
        current_hp=270,
        max_hp=270,
        level=84,
        stats={"hp": 270, "atk": 185, "def": 240, "spa": 220, "spd": 245, "spe": 180},
        moves=[
            MoveInfo(id="hydrocannon", name="Hydro Cannon", type="water", base_power=150, accuracy=0.90, category="special"),
            MoveInfo(id="blizzard", name="Blizzard", type="ice", base_power=110, accuracy=0.70, category="special"),
            MoveInfo(id="flashcannon", name="Flash Cannon", type="steel", base_power=80, accuracy=1.00, category="special"),
            MoveInfo(id="focusblast", name="Focus Blast", type="fighting", base_power=120, accuracy=0.70, category="special"),
        ],
        item="mystic water",
        tera_type="water",
    )

    # 4. Venusaur (Bulky Grass/Poison Tank)
    venusaur = PokemonState(
        species="Red-Venusaur",
        types=("grass", "poison"),
        current_hp=275,
        max_hp=275,
        level=84,
        stats={"hp": 275, "atk": 175, "def": 200, "spa": 260, "spd": 240, "spe": 195},
        moves=[
            MoveInfo(id="gigadrain", name="Giga Drain", type="grass", base_power=75, accuracy=1.00, category="special"),
            MoveInfo(id="sludgebomb", name="Sludge Bomb", type="poison", base_power=90, accuracy=1.00, category="special"),
            MoveInfo(id="sleeppowder", name="Sleep Powder", type="grass", base_power=0, accuracy=0.75, category="status"),
            MoveInfo(id="earthpower", name="Earth Power", type="ground", base_power=90, accuracy=1.00, category="special"),
        ],
        item="black sludge",
        tera_type="grass",
    )

    # 5. Snorlax (Immense HP Wall)
    snorlax = PokemonState(
        species="Red-Snorlax",
        types=("normal",),
        current_hp=420,
        max_hp=420,
        level=82,
        stats={"hp": 420, "atk": 280, "def": 160, "spa": 140, "spd": 280, "spe": 110},
        moves=[
            MoveInfo(id="bodyslam", name="Body Slam", type="normal", base_power=85, accuracy=1.00, category="physical"),
            MoveInfo(id="heavyslam", name="Heavy Slam", type="steel", base_power=100, accuracy=1.00, category="physical"),
            MoveInfo(id="crunch", name="Crunch", type="dark", base_power=80, accuracy=1.00, category="physical"),
            MoveInfo(id="rest", name="Rest", type="psychic", base_power=0, accuracy=1.00, category="status"),
        ],
        item="leftovers",
        tera_type="normal",
    )

    # 6. Lapras (Water/Ice Bulky Anchor)
    lapras = PokemonState(
        species="Red-Lapras",
        types=("water", "ice"),
        current_hp=370,
        max_hp=370,
        level=80,
        stats={"hp": 370, "atk": 170, "def": 180, "spa": 220, "spd": 215, "spe": 145},
        moves=[
            MoveInfo(id="icebeam", name="Ice Beam", type="ice", base_power=90, accuracy=1.00, category="special"),
            MoveInfo(id="surf", name="Surf", type="water", base_power=90, accuracy=1.00, category="special"),
            MoveInfo(id="thunderbolt", name="Thunderbolt", type="electric", base_power=90, accuracy=1.00, category="special"),
            MoveInfo(id="psychic", name="Psychic", type="psychic", base_power=90, accuracy=1.00, category="special"),
        ],
        item="sitrus berry",
        tera_type="water",
    )

    return [pikachu, charizard, blastoise, venusaur, snorlax, lapras]


CANDIDATE_POOL: List[PokemonState] = [
    PokemonState(species="Garchomp", types=("dragon", "ground"), current_hp=357, max_hp=357, stats={"hp": 357, "atk": 359, "def": 226, "spa": 176, "spd": 206, "spe": 303}, moves=[MoveInfo(id="earthquake", name="Earthquake", type="ground", base_power=100, accuracy=1.0, category="physical"), MoveInfo(id="outrage", name="Outrage", type="dragon", base_power=120, accuracy=1.0, category="physical")]),
    PokemonState(species="Tyranitar", types=("rock", "dark"), current_hp=341, max_hp=341, stats={"hp": 341, "atk": 367, "def": 256, "spa": 206, "spd": 236, "spe": 141}, moves=[MoveInfo(id="stoneedge", name="Stone Edge", type="rock", base_power=100, accuracy=0.8, category="physical"), MoveInfo(id="crunch", name="Crunch", type="dark", base_power=80, accuracy=1.0, category="physical")]),
    PokemonState(species="Lucario", types=("fighting", "steel"), current_hp=281, max_hp=281, stats={"hp": 281, "atk": 319, "def": 176, "spa": 329, "spd": 176, "spe": 279}, moves=[MoveInfo(id="aurasphere", name="Aura Sphere", type="fighting", base_power=80, accuracy=1.0, category="special"), MoveInfo(id="flashcannon", name="Flash Cannon", type="steel", base_power=80, accuracy=1.0, category="special")]),
    PokemonState(species="Gengar", types=("ghost", "poison"), current_hp=261, max_hp=261, stats={"hp": 261, "atk": 149, "def": 156, "spa": 359, "spd": 186, "spe": 319}, moves=[MoveInfo(id="shadowball", name="Shadow Ball", type="ghost", base_power=80, accuracy=1.0, category="special"), MoveInfo(id="sludgebomb", name="Sludge Bomb", type="poison", base_power=90, accuracy=1.0, category="special")]),
    PokemonState(species="Dragonite", types=("dragon", "flying"), current_hp=323, max_hp=323, stats={"hp": 323, "atk": 367, "def": 226, "spa": 216, "spd": 236, "spe": 196}, moves=[MoveInfo(id="extremespeed", name="Extreme Speed", type="normal", base_power=80, accuracy=1.0, category="physical"), MoveInfo(id="outrage", name="Outrage", type="dragon", base_power=120, accuracy=1.0, category="physical")]),
    PokemonState(species="Metagross", types=("steel", "psychic"), current_hp=301, max_hp=301, stats={"hp": 301, "atk": 369, "def": 296, "spa": 206, "spd": 216, "spe": 176}, moves=[MoveInfo(id="meteormash", name="Meteor Mash", type="steel", base_power=90, accuracy=0.9, category="physical"), MoveInfo(id="zenheadbutt", name="Zen Headbutt", type="psychic", base_power=80, accuracy=0.9, category="physical")]),
    PokemonState(species="Salamence", types=("dragon", "flying"), current_hp=331, max_hp=331, stats={"hp": 331, "atk": 369, "def": 196, "spa": 256, "spd": 196, "spe": 299}, moves=[MoveInfo(id="dracometeor", name="Draco Meteor", type="dragon", base_power=130, accuracy=0.9, category="special"), MoveInfo(id="flamethrower", name="Flamethrower", type="fire", base_power=90, accuracy=1.0, category="special")]),
    PokemonState(species="Scizor", types=("bug", "steel"), current_hp=281, max_hp=281, stats={"hp": 281, "atk": 359, "def": 236, "spa": 131, "spd": 196, "spe": 166}, moves=[MoveInfo(id="bulletpunch", name="Bullet Punch", type="steel", base_power=40, accuracy=1.0, category="physical"), MoveInfo(id="xscissor", name="X-Scissor", type="bug", base_power=80, accuracy=1.0, category="physical")]),
    PokemonState(species="Gyarados", types=("water", "flying"), current_hp=331, max_hp=331, stats={"hp": 331, "atk": 349, "def": 194, "spa": 140, "spd": 236, "spe": 201}, moves=[MoveInfo(id="waterfall", name="Waterfall", type="water", base_power=80, accuracy=1.0, category="physical"), MoveInfo(id="icefang", name="Ice Fang", type="ice", base_power=65, accuracy=0.95, category="physical")]),
    PokemonState(species="Garchomp-Alt", types=("dragon", "ground"), current_hp=357, max_hp=357, stats={"hp": 357, "atk": 359, "def": 226, "spa": 176, "spd": 206, "spe": 303}, moves=[MoveInfo(id="earthquake", name="Earthquake", type="ground", base_power=100, accuracy=1.0, category="physical")]),
    PokemonState(species="Gardevoir", types=("psychic", "fairy"), current_hp=277, max_hp=277, stats={"hp": 277, "atk": 149, "def": 166, "spa": 349, "spd": 266, "spe": 196}, moves=[MoveInfo(id="moonblast", name="Moonblast", type="fairy", base_power=95, accuracy=1.0, category="special"), MoveInfo(id="psychic", name="Psychic", type="psychic", base_power=90, accuracy=1.0, category="special")]),
    PokemonState(species="Milotic", types=("water",), current_hp=331, max_hp=331, stats={"hp": 331, "atk": 140, "def": 194, "spa": 236, "spd": 286, "spe": 198}, moves=[MoveInfo(id="surf", name="Surf", type="water", base_power=90, accuracy=1.0, category="special"), MoveInfo(id="icebeam", name="Ice Beam", type="ice", base_power=90, accuracy=1.0, category="special")]),
    PokemonState(species="Infernape", types=("fire", "fighting"), current_hp=293, max_hp=293, stats={"hp": 293, "atk": 287, "def": 178, "spa": 287, "spd": 178, "spe": 315}, moves=[MoveInfo(id="flareblitz", name="Flare Blitz", type="fire", base_power=120, accuracy=1.0, category="physical"), MoveInfo(id="closecombat", name="Close Combat", type="fighting", base_power=120, accuracy=1.0, category="physical")]),
    PokemonState(species="Weavile", types=("dark", "ice"), current_hp=281, max_hp=281, stats={"hp": 281, "atk": 339, "def": 166, "spa": 112, "spd": 206, "spe": 349}, moves=[MoveInfo(id="iceshard", name="Ice Shard", type="ice", base_power=40, accuracy=1.0, category="physical"), MoveInfo(id="nightslash", name="Night Slash", type="dark", base_power=70, accuracy=1.0, category="physical")]),
    PokemonState(species="Magnezone", types=("electric", "steel"), current_hp=281, max_hp=281, stats={"hp": 281, "atk": 158, "def": 266, "spa": 359, "spd": 216, "spe": 140}, moves=[MoveInfo(id="thunderbolt", name="Thunderbolt", type="electric", base_power=90, accuracy=1.0, category="special"), MoveInfo(id="flashcannon", name="Flash Cannon", type="steel", base_power=80, accuracy=1.0, category="special")]),
]


def generate_daily_draft_pool(date_str: str, pool_size: int = 12) -> List[PokemonState]:
    """Deterministically generates the 12-Pokémon draft candidates for a calendar date."""
    # Compute deterministic integer seed from date string hash
    hash_digest = hashlib.sha256(date_str.strip().encode("utf-8")).hexdigest()
    seed = int(hash_digest[:8], 16)

    rng = random.Random(seed)
    # Sample without replacement
    candidates = rng.sample(CANDIDATE_POOL, min(pool_size, len(CANDIDATE_POOL)))
    return [copy.deepcopy(c) for c in candidates]


def auto_draft(pool: List[PokemonState], team_size: int = 6) -> List[PokemonState]:
    """Default bot draft: the ``team_size`` candidates with the highest HP + Atk + SpA."""
    ranked = sorted(
        pool,
        key=lambda p: p.stats.get("hp", 0) + p.stats.get("atk", 0) + p.stats.get("spa", 0),
        reverse=True,
    )
    return [copy.deepcopy(p) for p in ranked[:team_size]]


def validate_draft_selection(pool: List[PokemonState], chosen_species: List[str]) -> List[PokemonState]:
    """Validates that exactly 6 unique Pokémon are drafted from the offered pool."""
    if len(chosen_species) != 6:
        raise ValueError(f"Draft must contain exactly 6 Pokémon, but received {len(chosen_species)}.")

    chosen_set = set(s.strip().lower() for s in chosen_species)
    if len(chosen_set) != 6:
        raise ValueError("Draft selections must be unique with no duplicate Pokémon.")

    pool_lookup = {p.species.lower(): p for p in pool}
    selected_team: List[PokemonState] = []

    for name in chosen_species:
        key = name.strip().lower()
        if key not in pool_lookup:
            raise ValueError(f"'{name}' was not found in the offered draft pool.")
        selected_team.append(copy.deepcopy(pool_lookup[key]))

    return selected_team
