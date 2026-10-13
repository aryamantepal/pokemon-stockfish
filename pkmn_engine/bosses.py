"""Canonical boss trainers (Champion Red, and future rotations such as Cynthia).

Each boss is a JSON file in ``pkmn_engine/data/bosses/`` holding a team exactly as
it appears in a source game, plus a citation of where it came from. Stats are
derived from Gen 9 base stats (``data/dex_gen9.json``, from Pokémon Showdown's dex)
with the set's level, IVs and EVs, so every boss plays under the same rules.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from pkmn_engine.state import MoveInfo, PokemonState

DATA_DIR = Path(__file__).parent / "data"
BOSS_DIR = DATA_DIR / "bosses"
STAT_KEYS = ("hp", "atk", "def", "spa", "spd", "spe")


@dataclass
class Boss:
    id: str
    trainer: str
    title: str
    avatar: str
    location: str
    source: Dict[str, Any]
    team: List[PokemonState] = field(default_factory=list)
    aliases: List[str] = field(default_factory=list)
    notes: str = ""


@lru_cache(maxsize=None)
def _dex() -> Dict[str, Any]:
    return json.loads((DATA_DIR / "dex_gen9.json").read_text(encoding="utf-8"))


def _per_stat(value: Any, default: int) -> Dict[str, int]:
    if isinstance(value, dict):
        return {k: int(value.get(k, default)) for k in STAT_KEYS}
    return {k: int(value if value is not None else default) for k in STAT_KEYS}


def calculate_stats(base: Dict[str, int], level: int, ivs: Dict[str, int], evs: Dict[str, int]) -> Dict[str, int]:
    """Gen 3+ stat formula with a neutral nature."""
    stats = {}
    for key in STAT_KEYS:
        core = (2 * base[key] + ivs[key] + evs[key] // 4) * level // 100
        stats[key] = core + level + 10 if key == "hp" else core + 5
    return stats


def _build_move(name: str) -> MoveInfo:
    data = _dex()["moves"].get(name)
    if data is None:
        raise KeyError(f"Move '{name}' is missing from data/dex_gen9.json")
    return MoveInfo(
        id=data["id"],
        name=name,
        type=data["type"],
        base_power=data["basePower"],
        accuracy=data["accuracy"],
        category=data["category"],
        current_pp=data["pp"],
        max_pp=data["pp"],
    )


def _build_pokemon(entry: Dict[str, Any], ivs: Dict[str, int], evs: Dict[str, int], owner: str) -> PokemonState:
    species = _dex()["species"].get(entry["species"])
    if species is None:
        raise KeyError(f"Species '{entry['species']}' is missing from data/dex_gen9.json")
    stats = calculate_stats(species["baseStats"], entry["level"], ivs, evs)
    return PokemonState(
        species=f"{owner}-{entry['species']}",
        types=tuple(species["types"]),
        current_hp=stats["hp"],
        max_hp=stats["hp"],
        stats=stats,
        moves=[_build_move(m) for m in entry["moves"]],
        item=(entry.get("item") or None) and entry["item"].lower(),
        level=entry["level"],
        tera_type=species["types"][0],
    )


@lru_cache(maxsize=None)
def _load_all() -> Dict[str, Boss]:
    bosses: Dict[str, Boss] = {}
    for path in sorted(BOSS_DIR.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        ivs = _per_stat(raw.get("ivs"), 31)
        evs = _per_stat(raw.get("evs"), 0)
        boss = Boss(
            id=raw["id"],
            trainer=raw["trainer"],
            title=raw["title"],
            avatar=raw["avatar"],
            location=raw["location"],
            source=raw["source"],
            team=[_build_pokemon(e, ivs, evs, raw["trainer"]) for e in raw["party"]],
            aliases=list(raw.get("aliases", [])),
            notes=raw.get("notes", ""),
        )
        bosses[boss.id] = boss
    return bosses


def list_bosses() -> List[str]:
    """Ids of every canonical boss team, e.g. ['red-crystal', 'red-hgss']."""
    return sorted(_load_all())


def get_boss(boss_id: str = "red") -> Boss:
    """Returns a fresh copy of a boss by id or alias ("red" -> "red-hgss")."""
    key = boss_id.strip().lower()
    bosses = _load_all()
    boss: Optional[Boss] = bosses.get(key) or next((b for b in bosses.values() if key in b.aliases), None)
    if boss is None:
        raise KeyError(f"Unknown boss '{boss_id}'. Available: {', '.join(list_bosses())}")
    return copy.deepcopy(boss)
