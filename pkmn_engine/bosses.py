"""Famous trainers' lineups (Champions Red, Cynthia, Leon and others).

Each boss is a JSON file in ``pkmn_engine/data/bosses/`` holding a team exactly as
it appears in a source game, plus a citation of where it came from. The file keeps
the game's own IVs/EVs under ``canonical_stats``; battles use its ``battle`` block
(perfect IVs and focused EVs on the canonical species, levels, moves and items).
Stats are derived from Gen 9 base stats (``data/dex_gen9.json``, from Pokémon
Showdown's dex).
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, cast

from pkmn_engine.state import MoveInfo, PokemonState

DATA_DIR = Path(__file__).parent / "data"
BOSS_DIR = DATA_DIR / "bosses"
STAT_KEYS = ("hp", "atk", "def", "spa", "spd", "spe")
MAX_EVS = 252
EV_TOTAL = 508  # 252 + 252 + 4
EXPORT_STAT = {"hp": "HP", "atk": "Atk", "def": "Def", "spa": "SpA", "spd": "SpD", "spe": "Spe"}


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
    sets: List[Dict[str, Any]] = field(default_factory=list)  # the party as written in the JSON
    rules: Dict[str, Any] = field(default_factory=dict)  # the stat rules battles use
    substitutions: List[Dict[str, str]] = field(default_factory=list)  # moves Gen 9 removed, and what replaced them


@lru_cache(maxsize=None)
def _dex() -> Dict[str, Any]:
    return cast(Dict[str, Any], json.loads((DATA_DIR / "dex_gen9.json").read_text(encoding="utf-8")))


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


def focused_evs(base: Dict[str, int], moves: List[MoveInfo]) -> Dict[str, int]:
    """252 EVs in each of the two highest relevant base stats, the last 4 in HP.

    Atk only counts if the Pokémon has a physical attack and SpA only if it has a
    special one. If HP is one of the two, the leftover goes to the next-best stat.
    """
    damaging = {m.category for m in moves if m.category != "status" and m.base_power > 0}
    candidates = [k for k in STAT_KEYS if k not in ("atk", "spa")]
    candidates += [k for k, cat in (("atk", "physical"), ("spa", "special")) if cat in damaging]
    ranked = sorted(candidates, key=lambda k: (-base[k], STAT_KEYS.index(k)))
    evs = dict.fromkeys(STAT_KEYS, 0)
    for key in ranked[:2]:
        evs[key] = MAX_EVS
    leftover = "hp" if "hp" not in ranked[:2] else ranked[2]
    evs[leftover] += EV_TOTAL - 2 * MAX_EVS
    return evs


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


def build_pokemon(entry: Dict[str, Any], level: int, rules: Dict[str, Any], owner: Optional[str] = None) -> PokemonState:
    """Builds a battle-ready Pokémon from a set (species, moves, item) and stat rules."""
    species = _dex()["species"].get(entry["species"])
    if species is None:
        raise KeyError(f"Species '{entry['species']}' is missing from data/dex_gen9.json")
    moves = [_build_move(m) for m in entry["moves"]]
    ivs = _per_stat(rules.get("ivs"), 31)
    evs = focused_evs(species["baseStats"], moves) if rules.get("evs") == "focused" else _per_stat(rules.get("evs"), 0)
    stats = calculate_stats(species["baseStats"], level, ivs, evs)
    return PokemonState(
        species=f"{owner}-{entry['species']}" if owner else entry["species"],
        types=tuple(species["types"]),
        current_hp=stats["hp"],
        max_hp=stats["hp"],
        stats=stats,
        moves=moves,
        item=(entry.get("item") or None) and entry["item"].lower(),
        level=level,
        tera_type=species["types"][0],
    )


@lru_cache(maxsize=None)
def _load_all() -> Dict[str, Boss]:
    bosses: Dict[str, Boss] = {}
    for path in sorted(BOSS_DIR.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        rules = raw.get("battle") or raw["canonical_stats"]
        boss = Boss(
            id=raw["id"],
            trainer=raw["trainer"],
            title=raw["title"],
            avatar=raw["avatar"],
            location=raw["location"],
            source=raw["source"],
            team=[build_pokemon(e, e["level"], rules, owner=raw["trainer"]) for e in raw["party"]],
            aliases=list(raw.get("aliases", [])),
            notes=raw.get("notes", ""),
            sets=raw["party"],
            rules=rules,
            substitutions=list(raw.get("substitutions", [])),
        )
        bosses[boss.id] = boss
    return bosses


def showdown_team(boss_id: str, level: Optional[int] = None) -> str:
    """The lineup as a Showdown team export, for a bot to send when it accepts a challenge.

    Stats follow the boss's ``battle`` rules (perfect IVs, focused EVs, neutral nature). A set's
    ``ability`` is used when the JSON gives one, else the species' first listed ability.
    ``level`` replaces every canonical level; leave it None for canon levels.
    """
    boss = get_boss(boss_id)
    dex = _dex()
    blocks = []
    for entry, mon in zip(boss.sets, boss.team):
        species = dex["species"][entry["species"]]
        lines = [entry["species"] + (f" @ {entry['item']}" if entry.get("item") else "")]
        lines.append(f"Ability: {entry.get('ability') or species['ability']}")
        lines.append(f"Level: {level or entry['level']}")
        evs = focused_evs(species["baseStats"], mon.moves) if boss.rules.get("evs") == "focused" else _per_stat(boss.rules.get("evs"), 0)
        ivs = _per_stat(boss.rules.get("ivs"), 31)
        if any(evs.values()):
            lines.append("EVs: " + " / ".join(f"{v} {EXPORT_STAT[k]}" for k, v in evs.items() if v))
        lines.append("Hardy Nature")
        if any(v != 31 for v in ivs.values()):
            lines.append("IVs: " + " / ".join(f"{v} {EXPORT_STAT[k]}" for k, v in ivs.items() if v != 31))
        lines.extend(f"- {m}" for m in entry["moves"])
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def trainer_names() -> List[str]:
    """The trainers' names, as the owner tag in a team's species labels ("Red-Pikachu")."""
    return sorted({boss.trainer for boss in _load_all().values()})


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
