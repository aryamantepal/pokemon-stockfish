"""The Arena's extra Showdown formats (deploy/showdown-custom-formats.ts)."""

import re
from pathlib import Path

import pytest

from arena.bots import LONG_TIMER_FORMAT, VARIANTS, to_id
from arena.trainers import trainer_format, trainer_formats
from pkmn_engine.bosses import list_bosses

ROOT = Path(__file__).resolve().parents[1]
CUSTOM = ROOT / "deploy" / "showdown-custom-formats.ts"
SHOWDOWN = ROOT / ".showdown"
BASE_RULES = ["PotD", "Obtainable", "Species Clause", "HP Percentage Mod", "Cancel Mod", "Sleep Clause Mod", "Illusion Level Mod"]
TIMER_RULES = ["Timer Starting = 1200", "Timer Add Per Turn = 30", "Timer Max Per Turn = 300", "Timer Max First Turn = 300"]


def quoted_list(text: str) -> list[str]:
    return re.findall(r"'([^']+)'", text)


def test_long_timer_format_is_the_variant_format():
    text = CUSTOM.read_text(encoding="utf-8")
    name = re.search(r'name: "([^"]+)"', text).group(1)
    assert name == "[Gen 9] Random Battle (Long Timer)"
    assert to_id(name) == LONG_TIMER_FORMAT
    assert LONG_TIMER_FORMAT in [v.battle_format for v in VARIANTS]


def test_long_timer_format_is_random_battle_plus_the_timer():
    text = CUSTOM.read_text(encoding="utf-8").split('name: "[Gen 9] Random Battle (Long Timer)"')[1]
    assert "mod: 'gen9'" in text and "team: 'random'" in text
    assert quoted_list(re.search(r"ruleset: \[(.*?)\]", text, re.S).group(1)) == BASE_RULES + TIMER_RULES


@pytest.mark.skipif(not (SHOWDOWN / "config" / "formats.ts").is_file(), reason="needs scripts/setup_showdown.sh")
def test_base_rules_match_showdowns_random_battle():
    formats = (SHOWDOWN / "config" / "formats.ts").read_text(encoding="utf-8")
    random_battle = re.search(r'name: "\[Gen 9\] Random Battle",.*?ruleset: \[(.*?)\]', formats, re.S).group(1)
    assert quoted_list(random_battle) == BASE_RULES


def test_setup_script_installs_the_formats():
    setup = (ROOT / "scripts" / "setup_showdown.sh").read_text(encoding="utf-8")
    assert 'cp "$ROOT/deploy/showdown-custom-formats.ts" "$DEST/config/custom-formats.ts"' in setup
    assert "setup_showdown.sh" in (ROOT / "deploy" / "install.sh").read_text(encoding="utf-8")


def trainer_table(text: str) -> dict[str, str]:
    """Lineup id -> display name, from the TRAINERS list in the formats file."""
    return dict(re.findall(r"\['([a-z0-9-]+)', '([^']+)'\]", re.search(r"const TRAINERS.*?\n\];", text, re.S).group(0)))


def test_trainer_formats_cover_every_lineup_and_level_rule():
    text = CUSTOM.read_text(encoding="utf-8")
    table = trainer_table(text)
    assert sorted(table) == list_bosses()
    levels = re.search(r"const TRAINER_LEVEL_RULES.*?\n\];", text, re.S).group(0)
    assert re.findall(r"\[\[(.*?)\], '(.*?)'\]", levels) == [
        ("", ""), ("'Adjust Level = 50'", " (Lv. 50)"), ("'Adjust Level = 100'", " (Lv. 100)")]
    # Showdown's format id is the name without punctuation; arena.trainers builds the id from the lineup id
    ids = set()
    for lineup, name in table.items():
        for suffix, level in (("", None), (" (Lv. 50)", 50), (" (Lv. 100)", 100)):
            assert to_id(f"[Gen 9] Trainer {name}{suffix}") == trainer_format(lineup, level)
            ids.add(trainer_format(lineup, level))
    assert ids == set(trainer_formats())


def test_trainer_formats_leave_out_the_clauses_a_lineup_breaks():
    text = CUSTOM.read_text(encoding="utf-8")
    ruleset = re.search(r"trainerFormats\.push\(\{.*?ruleset: \[(.*?)\]", text, re.S).group(1)
    rules = quoted_list(ruleset)
    assert "Obtainable" not in rules and "Species Clause" not in rules and "OHKO Clause" not in rules
    assert "...levelRules" in ruleset and "Max Level = 100" in rules and "Team Preview" in rules
    assert "...trainerFormats" in text
