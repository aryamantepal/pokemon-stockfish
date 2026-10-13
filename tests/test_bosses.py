from pathlib import Path

import pytest

from pkmn_engine.bosses import build_draft_pool, calculate_stats, focused_evs, get_boss, list_bosses
from pkmn_engine.daily import CANDIDATE_POOL, generate_daily_draft_pool, get_boss_team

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


STAT_KEYS = ("hp", "atk", "def", "spa", "spd", "spe")


def test_red_is_perfect_on_canonical_sets():
    # Battle rules: IV 31 everywhere + focused EVs. Pikachu's moves are 3 physical + Thunderbolt,
    # so its two best relevant stats are Spe (90) and Atk (55); the last 4 EVs go to HP.
    pikachu = get_boss("red-hgss").team[0]
    evs = {"hp": 4, "atk": 252, "def": 0, "spa": 0, "spd": 0, "spe": 252}
    assert pikachu.stats == calculate_stats(
        {"hp": 35, "atk": 55, "def": 40, "spa": 50, "spd": 50, "spe": 90}, 88, dict.fromkeys(STAT_KEYS, 31), evs
    )
    assert (pikachu.stats["hp"], pikachu.stats["atk"], pikachu.stats["spe"]) == (187, 184, 246)
    assert pikachu.max_hp == 187 and pikachu.level == 88


def test_canonical_stats_are_still_recorded():
    import json

    raw = json.loads((Path(__file__).parent.parent / "pkmn_engine/data/bosses/red-hgss.json").read_text())
    assert raw["canonical_stats"] == {"ivs": 30, "evs": 0, "nature": "neutral"}
    assert raw["battle"]["ivs"] == 31 and raw["battle"]["evs"] == "focused"


def test_focused_evs_rule():
    from pkmn_engine.state import MoveInfo

    special = [MoveInfo(id="surf", name="Surf", type="water", base_power=90, accuracy=1.0, category="special")]
    # Snorlax-like spread with only special attacks: HP 160 and SpD 110 win (Atk 110 is ignored);
    # HP is maxed, so the last 4 EVs go to the next-best stat, Def 65.
    evs = focused_evs({"hp": 160, "atk": 110, "def": 65, "spa": 65, "spd": 110, "spe": 30}, special)
    assert evs == {"hp": 252, "atk": 0, "def": 4, "spa": 0, "spd": 252, "spe": 0}
    assert sum(evs.values()) == 508


def test_draft_pool_scaled_to_reds_level():
    boss = get_boss("red")
    assert boss.draft_level == 88 == max(m.level for m in boss.team)
    pool = build_draft_pool("red")
    assert len(pool) == 14 and all(m.level == 88 for m in pool)
    assert [m.species for m in CANDIDATE_POOL] == [m.species for m in pool]
    assert "Garchomp-Alt" not in {m.species for m in pool}
    assert all(len(m.moves) == 4 for m in pool)
    # Gen 9 legality fixes
    movesets = {m.species: {mv.name for mv in m.moves} for m in pool}
    assert "Moonblast" not in movesets["Milotic"] and "Scald" in movesets["Milotic"]
    assert "Volt Tackle" not in movesets["Magnezone"] and "Volt Switch" in movesets["Magnezone"]


def test_daily_draft_uses_scaled_pool():
    picks = generate_daily_draft_pool("2026-10-13")
    assert len(picks) == 12 and all(m.level == 88 for m in picks)
    assert generate_daily_draft_pool("2026-10-13")[0].species == picks[0].species


def test_move_data_comes_from_dex():
    blastoise = get_boss("red-hgss").team[5]
    hydro_cannon = next(m for m in blastoise.moves if m.name == "Hydro Cannon")
    assert (hydro_cannon.type, hydro_cannon.base_power, hydro_cannon.accuracy, hydro_cannon.category) == (
        "water", 150, 0.9, "special"
    )


def test_get_boss_returns_independent_copies():
    first = get_boss("red")
    first.team[0].current_hp = 0
    assert get_boss("red").team[0].current_hp == 187
    assert get_boss_team("red")[0].current_hp == 187


def test_unknown_boss_raises():
    with pytest.raises(KeyError, match="Available"):
        get_boss("gary")


def test_web_boss_data_is_fresh():
    import importlib.util

    script = Path(__file__).parent.parent / "scripts" / "export_web_data.py"
    spec = importlib.util.spec_from_file_location("export_web_data", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    committed = (Path(__file__).parent.parent / "web" / "data" / "gamedata.js").read_text(encoding="utf-8")
    assert committed == module.render(), "Run: python scripts/export_web_data.py"
