"""Writes the data behind the front page's trainer picker (#45).

    python scripts/build_site_trainers.py            # trainers.json and random-sets.json
    python scripts/build_site_trainers.py --no-random-sets

``deploy/site/trainers.json`` lists each lineup (Pokémon, levels, source), the three level rules with
their Showdown format ids, and the hosted bots that play the trainer. It needs only this repo.

``deploy/site/random-sets.json`` is a pool of Gen 9 Random Battle sets for the page's "random six"
button. Showdown's own team generator makes them, on fixed seeds, so it needs a built Showdown
(``scripts/setup_showdown.sh``; ``SHOWDOWN_DIR`` overrides ``.showdown``) and Node.

Both files are checked in. tests/test_site_trainers.py fails when they differ from this script's output.
The page only renders them and never works out a format id or a battle result itself.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from arena.bots import HOSTED_BOTS, instance_usernames, serves_trainer_formats  # noqa: E402
from arena.trainers import LEVEL_RULES, trainer_format  # noqa: E402
from pkmn_engine.bosses import get_boss, list_bosses  # noqa: E402

SITE = ROOT / "deploy" / "site"
TRAINERS_JSON = SITE / "trainers.json"
RANDOM_SETS_JSON = SITE / "random-sets.json"
ARENA_ENV = ROOT / "deploy" / "arena.env"
CUSTOM_FORMATS = ROOT / "deploy" / "showdown-custom-formats.ts"
RANDOM_SET_TEAMS = 300
RANDOM_SETS_PER_SPECIES = 2

# The label after the lineup's name in the format's display name. deploy/showdown-custom-formats.ts has the same list.
LEVEL_LABELS: Dict[Optional[int], str] = {None: "", 50: " (Lv. 50)", 100: " (Lv. 100)"}
LEVEL_KEYS: Dict[Optional[int], str] = {None: "canon", 50: "50", 100: "100"}


def lineup_names() -> Dict[str, str]:
    """Lineup id -> display name ("Cynthia (Platinum)"), from the TRAINERS table in the formats file."""
    table = re.search(r"const TRAINERS.*?\n\];", CUSTOM_FORMATS.read_text(encoding="utf-8"), re.S).group(0)
    return dict(re.findall(r"\['([a-z0-9-]+)', '([^']+)'\]", table))


def copies_per_bot() -> int:
    for line in ARENA_ENV.read_text(encoding="utf-8").splitlines():
        key, _, value = line.split("#", 1)[0].partition("=")
        if key.strip() == "ARENA_INSTANCES":
            return int(value.strip().strip("\"'"))
    raise ValueError("ARENA_INSTANCES is not set in deploy/arena.env")


def build_trainers() -> Dict[str, Any]:
    names = lineup_names()
    trainers = []
    for boss_id in list_bosses():
        boss = get_boss(boss_id)
        formats = {
            LEVEL_KEYS[level]: {
                "id": trainer_format(boss_id, level),
                "name": f"[Gen 9] Trainer {names[boss_id]}{LEVEL_LABELS[level]}",
            }
            for level in LEVEL_RULES
        }
        trainers.append({
            "id": boss_id,
            "name": names[boss_id],
            "trainer": boss.trainer,
            "title": boss.title,
            "location": boss.location,
            "game": boss.source["game"],
            "source": boss.source["reference"],
            "source_url": boss.source["url"],
            "party": [
                {"species": e["species"], "level": e["level"], "item": e.get("item"), "moves": e["moves"]}
                for e in boss.sets
            ],
            "formats": formats,
        })
    copies = copies_per_bot()
    return {
        "levels": [{"key": LEVEL_KEYS[level], "label": "canon levels" if level is None else f"Lv. {level}", "level": level}
                   for level in LEVEL_RULES],
        "bots": [{"name": name, "copies": instance_usernames(name, copies)}
                 for name, _spec in HOSTED_BOTS if serves_trainer_formats(name)],
        "trainers": trainers,
    }


def build_random_sets(showdown_dir: Path) -> Dict[str, Any]:
    result = subprocess.run(
        ["node", str(ROOT / "scripts" / "random_sets.js"), str(showdown_dir), str(RANDOM_SET_TEAMS), str(RANDOM_SETS_PER_SPECIES)],
        capture_output=True, text=True, timeout=120, check=True,
    )
    return json.loads(result.stdout)


def dump(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"


def trainers_text() -> str:
    return dump(build_trainers())


def random_sets_text(showdown_dir: Path) -> str:
    return dump(build_random_sets(showdown_dir))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--no-random-sets", action="store_true", help="leave random-sets.json alone (no Showdown needed)")
    args = parser.parse_args()
    TRAINERS_JSON.write_text(trainers_text(), encoding="utf-8")
    print(f"wrote {TRAINERS_JSON.relative_to(ROOT)}")
    if not args.no_random_sets:
        showdown_dir = Path(os.environ.get("SHOWDOWN_DIR", ROOT / ".showdown"))
        RANDOM_SETS_JSON.write_text(random_sets_text(showdown_dir), encoding="utf-8")
        print(f"wrote {RANDOM_SETS_JSON.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
