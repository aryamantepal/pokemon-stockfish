"""Daily Red challenge mode: Boss roster and deterministic daily draft generation."""

from __future__ import annotations

import copy
import hashlib
import random
from typing import List

from pkmn_engine.bosses import build_draft_pool, get_boss
from pkmn_engine.state import PokemonState


def get_boss_team(boss_name: str = "red") -> List[PokemonState]:
    """Returns a canonical boss team; "red" is Champion Red's HGSS Mt. Silver team."""
    return get_boss(boss_name).team


# Draft candidates at the default boss's level (Red's ace, Lv. 88), from data/draft_pool.json
CANDIDATE_POOL: List[PokemonState] = build_draft_pool("red")


def generate_daily_draft_pool(date_str: str, pool_size: int = 12, boss_id: str = "red") -> List[PokemonState]:
    """Deterministically generates the 12-Pokémon draft candidates for a calendar date."""
    # Compute deterministic integer seed from date string hash
    hash_digest = hashlib.sha256(date_str.strip().encode("utf-8")).hexdigest()
    seed = int(hash_digest[:8], 16)

    rng = random.Random(seed)
    # Sample without replacement
    full_pool = build_draft_pool(boss_id)
    candidates = rng.sample(full_pool, min(pool_size, len(full_pool)))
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
