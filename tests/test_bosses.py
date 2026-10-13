from pathlib import Path

import pytest

from pkmn_engine.bosses import calculate_stats, get_boss, list_bosses
from pkmn_engine.daily import get_boss_team

# Transcribed from pret/pokeheartgold trainers.json (trainer 260) and pret/pokecrystal parties.asm (RedGroup)
HGSS_RED = [
    ("Pikachu", 88, "light ball", ["Volt Tackle", "Iron Tail", "Quick Attack", "Thunderbolt"]),
    ("Lapras", 80, None, ["Blizzard", "Brine", "Psychic", "Body Slam"]),
    ("Snorlax", 82, None, ["Shadow Ball", "Crunch", "Blizzard", "Giga Impact"]),
    ("Venusaur", 84, None, ["Sludge Bomb", "Giga Drain", "Sleep Powder", "Frenzy Plant"]),
    ("Charizard", 84, None, ["Flare Blitz", "Air Slash", "Blast Burn", "Dragon Pulse"]),
    ("Blastoise", 84, None, ["Focus Blast", "Hydro Cannon", "Blizzard", "Flash Cannon"]),
]
CRYSTAL_RED = [
    ("Pikachu", 81, ["Charm", "Quick Attack", "Thunderbolt", "Thunder"]),
    ("Espeon", 73, ["Mud-Slap", "Reflect", "Swift", "Psychic"]),
    ("Snorlax", 75, ["Amnesia", "Snore", "Rest", "Body Slam"]),
    ("Venusaur", 77, ["Sunny Day", "Giga Drain", "Synthesis", "Solar Beam"]),
    ("Charizard", 77, ["Flamethrower", "Wing Attack", "Slash", "Fire Spin"]),
    ("Blastoise", 77, ["Rain Dance", "Surf", "Blizzard", "Whirlpool"]),
]


def test_registry_lists_canonical_red_teams():
    assert {"red-hgss", "red-crystal"} <= set(list_bosses())


def test_red_alias_is_hgss_mt_silver():
    boss = get_boss("red")
    assert boss.id == "red-hgss"
    assert boss.avatar == "red"
    assert "HeartGold" in boss.source["game"]


def test_hgss_red_matches_game_data():
    team = get_boss("red-hgss").team
    assert [(m.species, m.level, m.item, [mv.name for mv in m.moves]) for m in team] == [
        (f"Red-{s}", lvl, item, moves) for s, lvl, item, moves in HGSS_RED
    ]


def test_crystal_red_matches_game_data():
    team = get_boss("red-crystal").team
    assert [(m.species, m.level, [mv.name for mv in m.moves]) for m in team] == [
        (f"Red-{s}", lvl, moves) for s, lvl, moves in CRYSTAL_RED
    ]


def test_stats_use_gen3_formula():
    # HGSS trainer IVs are 30 (difficulty 250), EVs 0, neutral nature
    pikachu = get_boss("red-hgss").team[0]
    assert pikachu.stats == calculate_stats(
        {"hp": 35, "atk": 55, "def": 40, "spa": 50, "spd": 50, "spe": 90},
        88,
        dict.fromkeys(("hp", "atk", "def", "spa", "spd", "spe"), 30),
        dict.fromkeys(("hp", "atk", "def", "spa", "spd", "spe"), 0),
    )
    assert pikachu.stats["hp"] == 186 and pikachu.max_hp == 186
    assert pikachu.stats["spe"] == 189


def test_move_data_comes_from_dex():
    blastoise = get_boss("red-hgss").team[5]
    hydro_cannon = next(m for m in blastoise.moves if m.name == "Hydro Cannon")
    assert (hydro_cannon.type, hydro_cannon.base_power, hydro_cannon.accuracy, hydro_cannon.category) == (
        "water", 150, 0.9, "special"
    )


def test_get_boss_returns_independent_copies():
    first = get_boss("red")
    first.team[0].current_hp = 0
    assert get_boss("red").team[0].current_hp == 186
    assert get_boss_team("red")[0].current_hp == 186


def test_unknown_boss_raises():
    with pytest.raises(KeyError, match="Available"):
        get_boss("gary")


def test_web_boss_data_is_fresh():
    import importlib.util

    script = Path(__file__).parent.parent / "scripts" / "export_web_data.py"
    spec = importlib.util.spec_from_file_location("export_web_data", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    committed = (Path(__file__).parent.parent / "web" / "data" / "bosses.js").read_text(encoding="utf-8")
    assert committed == module.render(), "Run: python scripts/export_web_data.py"
