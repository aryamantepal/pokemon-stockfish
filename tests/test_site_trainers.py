"""The front page's trainer picker data (scripts/build_site_trainers.py) and how the site ships it."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from arena.bots import HOSTED_BOTS, serves_trainer_formats
from arena.trainers import trainer_formats
from pkmn_engine.bosses import list_bosses

ROOT = Path(__file__).resolve().parents[1]
SHOWDOWN = Path(os.environ.get("SHOWDOWN_DIR", ROOT / ".showdown"))
BUILT_SHOWDOWN = (SHOWDOWN / "dist" / "sim").is_dir() and shutil.which("node") is not None

spec = importlib.util.spec_from_file_location("build_site_trainers", ROOT / "scripts" / "build_site_trainers.py")
build = importlib.util.module_from_spec(spec)
sys.modules["build_site_trainers"] = build
spec.loader.exec_module(build)


def test_checked_in_trainers_json_is_what_the_generator_writes():
    assert build.TRAINERS_JSON.read_text(encoding="utf-8") == build.trainers_text(), (
        "run python scripts/build_site_trainers.py")


@pytest.mark.skipif(not BUILT_SHOWDOWN, reason="needs scripts/setup_showdown.sh and node")
def test_checked_in_random_sets_are_what_the_generator_writes():
    assert build.RANDOM_SETS_JSON.read_text(encoding="utf-8") == build.random_sets_text(SHOWDOWN), (
        "run python scripts/build_site_trainers.py")


def test_every_lineup_lists_all_three_level_rules_with_real_format_ids():
    data = json.loads(build.TRAINERS_JSON.read_text(encoding="utf-8"))
    assert [t["id"] for t in data["trainers"]] == list_bosses()
    assert [l["key"] for l in data["levels"]] == ["canon", "50", "100"]
    known = trainer_formats()
    for trainer in data["trainers"]:
        assert len(trainer["party"]) == 6 and trainer["source_url"].startswith("https://")
        assert sorted(trainer["formats"]) == ["100", "50", "canon"]
        for key, fmt in trainer["formats"].items():
            assert fmt["id"] in known and known[fmt["id"]].boss_id == trainer["id"]
            assert fmt["name"].startswith("[Gen 9] Trainer ")


def test_difficulty_list_is_the_hosted_bots_that_take_trainer_challenges_weakest_first():
    data = json.loads(build.TRAINERS_JSON.read_text(encoding="utf-8"))
    assert [b["name"] for b in data["bots"]] == [name for name, _spec in HOSTED_BOTS]
    for bot in data["bots"]:
        assert bot["copies"][0] == bot["name"]
        assert len(bot["copies"]) == (1 if bot["name"] == "Arceus" else 2)  # Arceus is capped at one copy (arena.bots.MAX_COPIES)
        assert all(serves_trainer_formats(copy) for copy in bot["copies"])


def test_random_set_pool_holds_importable_blocks():
    pool = json.loads(build.RANDOM_SETS_JSON.read_text(encoding="utf-8"))
    assert len(pool) >= 6
    for species, blocks in pool.items():
        assert blocks
        for block in blocks:
            lines = block.split("\n")
            assert "Ability:" in block and "\n\n" not in block, species
            assert 1 <= sum(line.startswith("- ") for line in lines) <= 4, species
            assert all(line == line.rstrip() for line in lines), species


@pytest.mark.skipif(not BUILT_SHOWDOWN, reason="needs scripts/setup_showdown.sh and node")
def test_showdown_accepts_the_random_sets_in_a_trainer_format():
    installed = SHOWDOWN / "config" / "custom-formats.ts"
    if not installed.is_file() or installed.read_text() != (ROOT / "deploy" / "showdown-custom-formats.ts").read_text():
        pytest.skip("run scripts/setup_showdown.sh to install the current formats")
    pool = json.loads(build.RANDOM_SETS_JSON.read_text(encoding="utf-8"))
    sets = [blocks[0] for blocks in pool.values()]
    teams = {f"{battle_format}:{i}": "\n\n".join(sets[i:i + 6])
             for battle_format in ("gen9trainercynthiaplatinum", "gen9trainercynthiaplatinumlv50")
             for i in range(0, len(sets), 6)}
    result = subprocess.run(
        ["node", str(ROOT / "tests" / "trainer_teams_check.js"), str(SHOWDOWN)],
        input=json.dumps(teams), capture_output=True, text=True, timeout=300, check=True,
    )
    assert {key: found for key, found in json.loads(result.stdout).items() if found} == {}


def test_caddy_serves_the_picker_data_from_the_site_directory():
    caddyfile = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    matcher = next(line for line in caddyfile.splitlines() if line.strip().startswith("@site path"))
    for name in ("trainers.json", "random-sets.json"):
        assert f"/{name}" in matcher
        assert (ROOT / "deploy" / "site" / name).is_file()


def test_caddy_serves_the_header_pictures():
    """The header row is pictures only. Scyther replaces the Rampardos image; the bot stays Rampardos."""
    caddyfile = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    matcher = next(line for line in caddyfile.splitlines() if line.strip().startswith("@site path"))
    html = (ROOT / "deploy" / "site" / "index.html").read_text(encoding="utf-8")
    for name in ("magikarp", "scyther", "alakazam", "mewtwo", "arceus"):
        assert f"/mons/{name}.png" in matcher
        assert (ROOT / "deploy" / "site" / "mons" / f"{name}.png").is_file()
        assert f'src="mons/{name}.png"' in html
    assert "mons/rampardos.png" not in html
    assert "Rampardos" in html


def test_page_fetches_the_picker_data():
    html = (ROOT / "deploy" / "site" / "index.html").read_text(encoding="utf-8")
    assert "fetch('/trainers.json')" in html and "fetch('/random-sets.json')" in html
