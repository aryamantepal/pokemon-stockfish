from pathlib import Path

import pytest

from pkmn_engine.bosses import calculate_stats, focused_evs, get_boss, list_bosses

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


# Transcribed from the sources named in each lineup's "source" block. A move Gen 9 removed is listed as
# the move that replaced it (see the substitutions tests).
CYNTHIA = [  # pret/pokeplatinum res/trainers/data/champion_cynthia.json
    ("Spiritomb", 58, None, ["Dark Pulse", "Psychic", "Bug Buzz", "Shadow Ball"]),
    ("Roserade", 58, None, ["Energy Ball", "Sludge Bomb", "Toxic", "Extrasensory"]),
    ("Togekiss", 60, None, ["Air Slash", "Aura Sphere", "Water Pulse", "Shock Wave"]),
    ("Lucario", 60, None, ["Aura Sphere", "Extreme Speed", "Shadow Ball", "Stone Edge"]),
    ("Milotic", 58, None, ["Surf", "Ice Beam", "Mirror Coat", "Dragon Pulse"]),
    ("Garchomp", 62, "sitrus berry", ["Dragon Rush", "Earthquake", "Flamethrower", "Giga Impact"]),
]
LANCE = [  # pret/pokecrystal data/trainers/parties.asm, ChampionGroup
    ("Gyarados", 44, None, ["Flail", "Rain Dance", "Surf", "Hyper Beam"]),
    ("Dragonite", 47, None, ["Thunder Wave", "Twister", "Thunder", "Hyper Beam"]),
    ("Dragonite", 47, None, ["Thunder Wave", "Twister", "Blizzard", "Hyper Beam"]),
    ("Aerodactyl", 46, None, ["Wing Attack", "Ancient Power", "Rock Slide", "Hyper Beam"]),
    ("Charizard", 46, None, ["Flamethrower", "Wing Attack", "Slash", "Hyper Beam"]),
    ("Dragonite", 50, None, ["Fire Blast", "Safeguard", "Outrage", "Hyper Beam"]),
]
BLUE = [  # pret/pokered Rival3Data (Squirtle party); moves from the Gen 1 move-learning rule
    ("Pidgeot", 61, None, ["Whirlwind", "Wing Attack", "Agility", "Copycat"]),
    ("Alakazam", 59, None, ["Psybeam", "Recover", "Psychic", "Reflect"]),
    ("Rhydon", 61, None, ["Tail Whip", "Fury Attack", "Horn Drill", "Leer"]),
    ("Arcanine", 61, None, ["Roar", "Ember", "Leer", "Take Down"]),
    ("Exeggutor", 63, None, ["Bullet Seed", "Hypnosis", "Stomp"]),
    ("Blastoise", 65, None, ["Bite", "Withdraw", "Double-Edge", "Hydro Pump"]),
]
STEVEN = [  # Serebii ORAS Elite Four page
    ("Skarmory", 57, None, ["Toxic", "Aerial Ace", "Spikes", "Steel Wing"]),
    ("Claydol", 57, None, ["Reflect", "Light Screen", "Extrasensory", "Earth Power"]),
    ("Aggron", 57, None, ["Stone Edge", "Earthquake", "Iron Tail", "Dragon Claw"]),
    ("Cradily", 57, None, ["Giga Drain", "Ancient Power", "Sludge Bomb", "Confuse Ray"]),
    ("Armaldo", 57, None, ["X-Scissor", "Rock Blast", "Metal Claw", "Crush Claw"]),
    ("Metagross", 59, None, ["Bullet Punch", "Zen Headbutt", "Meteor Mash", "Giga Impact"]),
]
LEON = [  # Serebii Wyndon Stadium page, the party with no starter tag
    ("Aegislash", 62, None, ["Protect", "Shadow Ball", "Sacred Sword", "Flash Cannon"]),
    ("Dragapult", 62, None, ["Shadow Ball", "Flamethrower", "Thunderbolt", "Dragon Breath"]),
    ("Haxorus", 63, None, ["Poison Jab", "Iron Tail", "Outrage", "Earthquake"]),
    ("Seismitoad", 64, None, ["Toxic", "Drain Punch", "Liquidation", "Earthquake"]),
    ("Cinderace", 64, None, ["Pyro Ball", "Feint", "Acrobatics", "Quick Attack"]),
    ("Charizard", 65, None, ["Fire Blast", "Air Slash", "Solar Beam", "Ancient Power"]),
]
GEETA = [  # Serebii Scarlet/Violet Elite Four page
    ("Espathra", 61, None, ["Lumina Crash", "Dazzling Gleam", "Quick Attack", "Reflect"]),
    ("Gogoat", 61, None, ["Horn Leech", "Zen Headbutt", "Play Rough", "Bulk Up"]),
    ("Veluza", 61, None, ["Aqua Jet", "Liquidation", "Psycho Cut", "Ice Fang"]),
    ("Avalugg", 61, None, ["Avalanche", "Crunch", "Earthquake", "Body Press"]),
    ("Kingambit", 61, None, ["Iron Head", "Kowtow Cleave", "Zen Headbutt", "Stone Edge"]),
    ("Glimmora", 62, None, ["Tera Blast", "Sludge Wave", "Earth Power", "Dazzling Gleam"]),
]
LINEUPS = {
    "cynthia-platinum": ("Cynthia", CYNTHIA),
    "lance-crystal": ("Lance", LANCE),
    "blue-rb": ("Blue", BLUE),
    "steven-oras": ("Steven", STEVEN),
    "leon-swsh": ("Leon", LEON),
    "geeta-sv": ("Geeta", GEETA),
}
ALL_LINEUPS = sorted(LINEUPS) + ["red-hgss", "red-crystal"]
DATA_DIR = Path(__file__).parent.parent / "pkmn_engine/data"


def raw_boss(boss_id):
    import json

    return json.loads((DATA_DIR / "bosses" / f"{boss_id}.json").read_text())


def raw_dex():
    import json

    return json.loads((DATA_DIR / "dex_gen9.json").read_text())


def test_registry_lists_canonical_red_teams():
    assert {"red-hgss", "red-crystal"} <= set(list_bosses())


def test_registry_lists_the_trainer_lineups():
    assert set(LINEUPS) <= set(list_bosses())


@pytest.mark.parametrize("boss_id", sorted(LINEUPS))
def test_lineup_matches_its_source(boss_id):
    trainer, expected = LINEUPS[boss_id]
    boss = get_boss(boss_id)
    assert boss.trainer == trainer
    assert [(m.species, m.level, m.item, [mv.name for mv in m.moves]) for m in boss.team] == [
        (f"{trainer}-{s}", lvl, item, moves) for s, lvl, item, moves in expected
    ]


@pytest.mark.parametrize("boss_id", ALL_LINEUPS)
def test_lineup_cites_its_source_and_uses_known_pokemon_and_moves(boss_id):
    raw, dex = raw_boss(boss_id), raw_dex()
    assert raw["source"]["game"] and raw["source"]["reference"] and raw["source"]["url"].startswith("https://")
    assert len(raw["party"]) == 6
    for entry in raw["party"]:
        assert entry["species"] in dex["species"]
        assert 1 <= len(entry["moves"]) <= 4 and len(set(entry["moves"])) == len(entry["moves"])
        assert all(move in dex["moves"] for move in entry["moves"])
        assert 1 <= entry["level"] <= 100


@pytest.mark.parametrize("boss_id", ALL_LINEUPS)
def test_moves_gen9_removed_are_substituted_and_recorded(boss_id):
    raw, dex = raw_boss(boss_id), raw_dex()
    played = {move for entry in raw["party"] for move in entry["moves"]}
    assert not [m for m in played if dex["moves"][m].get("past")]
    for sub in raw.get("substitutions", []):
        assert dex["moves"][sub["original"]].get("past")
        assert sub["used"] in played and sub["original"] not in played
        assert sub["reason"] and any(e["species"] == sub["pokemon"] for e in raw["party"])


def test_substitutions_are_the_documented_ones():
    subs = {(b, s["pokemon"], s["original"], s["used"]) for b in LINEUPS for s in get_boss(b).substitutions}
    assert subs == {
        ("cynthia-platinum", "Spiritomb", "Silver Wind", "Bug Buzz"),
        ("blue-rb", "Pidgeot", "Mirror Move", "Copycat"),
        ("blue-rb", "Blastoise", "Skull Bash", "Double-Edge"),
        ("leon-swsh", "Aegislash", "King's Shield", "Protect"),
    }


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


def test_unknown_boss_raises():
    with pytest.raises(KeyError, match="Available"):
        get_boss("gary")
