"""The Arena's extra Showdown formats (deploy/showdown-custom-formats.ts)."""

import re
from pathlib import Path

import pytest

from arena.bots import LONG_TIMER_FORMAT, VARIANTS, to_id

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
    text = CUSTOM.read_text(encoding="utf-8")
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
