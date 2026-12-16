"""Teams that hosted bots play in gen9ou (arena/teams/gen9ou/, arena/team_pool.py)."""

import json
import os
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from arena.team_pool import TEAMS_DIR, default_pool, load_team_pool, pick_team

ROOT = Path(__file__).resolve().parents[1]
SHOWDOWN = Path(os.environ.get("SHOWDOWN_DIR", ROOT / ".showdown"))


def test_gen9ou_has_a_pool_and_other_formats_do_not():
    pool = default_pool("gen9ou")
    assert sorted(pool) == ["balance", "offense", "stall"]
    assert default_pool("gen9randombattle") is None


def test_every_team_is_six_distinct_pokemon_with_four_moves():
    for name, text in default_pool("gen9ou").items():
        blocks = [b for b in text.strip().split("\n\n") if b.strip()]
        species = [b.splitlines()[0].split(" @ ")[0] for b in blocks]
        assert len(species) == len(set(species)) == 6, name
        assert all(sum(line.startswith("- ") for line in b.splitlines()) == 4 for b in blocks), name


def test_load_team_pool_reads_txt_files_sorted(tmp_path):
    (tmp_path / "b.txt").write_text("B", encoding="utf-8")
    (tmp_path / "a.txt").write_text("A", encoding="utf-8")
    (tmp_path / "ignored.md").write_text("no", encoding="utf-8")
    assert list(load_team_pool(tmp_path).items()) == [("a", "A"), ("b", "B")]


def test_load_team_pool_refuses_a_missing_or_empty_directory(tmp_path):
    with pytest.raises(ValueError, match="no team directory"):
        load_team_pool(tmp_path / "nope")
    with pytest.raises(ValueError, match="no team files"):
        load_team_pool(tmp_path)


def test_pick_team_is_uniform_over_the_pool_and_seedable():
    pool = {"a": "A", "b": "B", "c": "C"}
    rng = random.Random(0)
    picks = [pick_team(pool, rng)[0] for _ in range(300)]
    assert set(picks) == {"a", "b", "c"}
    assert all(60 < picks.count(n) < 140 for n in pool)
    assert pick_team(pool, random.Random(1)) == pick_team(pool, random.Random(1))


@pytest.mark.skipif(
    not (SHOWDOWN / "dist" / "sim").is_dir() or shutil.which("node") is None,
    reason="needs scripts/setup_showdown.sh",
)
def test_showdown_accepts_every_team_in_gen9ou():
    """Showdown's own validator, the one a challenge to a MewtwoOU runs. Includes the older sample team."""
    teams = {f"gen9ou:{name}": text for name, text in default_pool("gen9ou").items()}
    teams["gen9ou:sample"] = (TEAMS_DIR / "gen9ou-sample.txt").read_text(encoding="utf-8")
    result = subprocess.run(
        ["node", str(ROOT / "tests" / "trainer_teams_check.js"), str(SHOWDOWN)],
        input=json.dumps(teams), capture_output=True, text=True, timeout=120, check=True,
    )
    assert {key: problems for key, problems in json.loads(result.stdout).items() if problems} == {}
